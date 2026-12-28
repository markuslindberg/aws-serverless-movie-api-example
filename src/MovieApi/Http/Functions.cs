using System.Diagnostics;
using System.Globalization;
using System.Net;
using System.Net.Http.Headers;
using System.Text;
using System.Text.Json;
using Amazon.DynamoDBv2;
using Amazon.DynamoDBv2.Model;
using Amazon.Lambda.APIGatewayEvents;
using Amazon.Lambda.Core;
using Amazon.Lambda.Serialization.SystemTextJson;
using Amazon.Runtime;
using MovieApi.Movies;
using MovieApi.Storage;

[assembly: LambdaSerializer(typeof(DefaultLambdaJsonSerializer))]

namespace MovieApi.Http;

public sealed class Functions
{
    private const int BodyLimit = 128 * 1024;
    private static readonly Lazy<Catalog> HostedCatalog = new(Configure);
    private readonly Func<Catalog> catalog;

    public Functions() : this(() => HostedCatalog.Value)
    {
    }

    internal Functions(Func<Catalog> catalog) => this.catalog = catalog;

    public Task<APIGatewayProxyResponse> List(APIGatewayProxyRequest request, ILambdaContext context) =>
        Run(nameof(List), request, context, async token =>
        {
            var query = new MovieQuery(Query(request, "genre"), QueryInt(request, "yearMin", 1000),
                QueryInt(request, "yearMax", 9999), QueryInt(request, "pageSize", 50), Query(request, "cursor"));
            return Json(200, await catalog().List(query, token));
        });

    public Task<APIGatewayProxyResponse> Create(APIGatewayProxyRequest request, ILambdaContext context) =>
        Run(nameof(Create), request, context, async token =>
        {
            var input = ReadBody(request);
            var saved = await catalog().Save(input, null, null, token);
            var result = WithVersion(201, saved);
            var prefix = request.RequestContext is { Stage: { Length: > 0 } stage, DomainName: { } domain } &&
                domain.Contains(".execute-api.", StringComparison.OrdinalIgnoreCase) ? $"/{Uri.EscapeDataString(stage)}" : "";
            result.Headers["Location"] = $"{prefix}/movies/{saved.Movie.MovieId}";
            return result;
        });

    public Task<APIGatewayProxyResponse> Get(APIGatewayProxyRequest request, ILambdaContext context) =>
        Run(nameof(Get), request, context, async token => WithVersion(200, await catalog().Get(MovieId(request), token)));

    public Task<APIGatewayProxyResponse> Replace(APIGatewayProxyRequest request, ILambdaContext context) =>
        Run(nameof(Replace), request, context, async token =>
        {
            var id = MovieId(request);
            var version = Version(request);
            var input = ReadBody(request);
            return WithVersion(200, await catalog().Save(input, id, version, token));
        });

    public Task<APIGatewayProxyResponse> Delete(APIGatewayProxyRequest request, ILambdaContext context) =>
        Run(nameof(Delete), request, context, async token =>
        {
            var id = MovieId(request);
            var version = Version(request);
            await catalog().Delete(id, version, token);
            return new APIGatewayProxyResponse { StatusCode = 204, Headers = Headers() };
        });

    public Task<APIGatewayProxyResponse> Characters(APIGatewayProxyRequest request, ILambdaContext context) =>
        Run(nameof(Characters), request, context, async token => Json(200, (await catalog().Get(MovieId(request), token)).Movie.Characters));

    public Task<APIGatewayProxyResponse> Directors(APIGatewayProxyRequest request, ILambdaContext context) =>
        Run(nameof(Directors), request, context, async token => Json(200, (await catalog().Get(MovieId(request), token)).Movie.Directors));

    public Task<APIGatewayProxyResponse> Live(APIGatewayProxyRequest request, ILambdaContext context) =>
        Run(nameof(Live), request, context, _ => Task.FromResult(Json(200, new { status = "Healthy" })));

    public Task<APIGatewayProxyResponse> Ready(APIGatewayProxyRequest request, ILambdaContext context) =>
        Run(nameof(Ready), request, context, async token =>
        {
            await catalog().Ready(token);
            return Json(200, new { status = "Healthy" });
        });

    private static async Task<APIGatewayProxyResponse> Run(string operation, APIGatewayProxyRequest request, ILambdaContext context,
        Func<CancellationToken, Task<APIGatewayProxyResponse>> action)
    {
        var start = Stopwatch.GetTimestamp();
        var traceId = context.AwsRequestId;
        var ready = operation == nameof(Ready);
        var cap = TimeSpan.FromSeconds(ready ? 1 : 8);
        var remaining = context.RemainingTime - TimeSpan.FromMilliseconds(250);
        using var deadline = new CancellationTokenSource(remaining > TimeSpan.Zero
            ? TimeSpan.FromTicks(Math.Min(remaining.Ticks, cap.Ticks)) : TimeSpan.Zero);
        APIGatewayProxyResponse response;
        string? failure = null;
        try
        {
            if (remaining <= TimeSpan.Zero)
            {
                throw new OperationCanceledException(deadline.Token);
            }

            response = await action(deadline.Token);
        }
        catch (MovieError error)
        {
            response = Problem(error.Status, error.Message, traceId);
            failure = error.Status >= 500 ? "CatalogUnavailable" : null;
        }
        catch (OperationCanceledException) when (deadline.IsCancellationRequested || remaining <= TimeSpan.Zero)
        {
            response = Problem(ready ? 503 : 504, "The request deadline was exceeded.", traceId);
            failure = "Deadline";
        }
        catch (AmazonServiceException error) when (ready || IsTransient(error))
        {
            response = Problem(503, "Movie storage is temporarily unavailable.", traceId);
            failure = error.GetType().Name;
        }
        catch (Exception error)
        {
            response = Problem(ready ? 503 : 500, ready ? "Readiness check failed." : "An unexpected error occurred.", traceId);
            failure = error.GetType().Name;
        }

        response.Headers["X-Request-Id"] = traceId;
        context.Logger.LogLine(JsonSerializer.Serialize(new
        {
            operation,
            status = response.StatusCode,
            traceId,
            gatewayId = request.RequestContext?.ExtendedRequestId,
            failure,
            elapsedMs = Stopwatch.GetElapsedTime(start).TotalMilliseconds,
            commit = (response.StatusCode is 200 or 201 or 204) &&
                (operation is nameof(Create) or nameof(Replace) or nameof(Delete)),
        }, CatalogJson.Options));
        return response;
    }

    private static bool IsTransient(AmazonServiceException error) =>
        error.StatusCode is HttpStatusCode.ServiceUnavailable or HttpStatusCode.TooManyRequests or HttpStatusCode.InternalServerError
        || error is ProvisionedThroughputExceededException or RequestLimitExceededException
        || error.ErrorCode is "ThrottlingException" or "TransactionInProgressException";

    private static Dictionary<string, string> Headers(string? contentType = null)
    {
        var headers = new Dictionary<string, string> { ["Cache-Control"] = "no-store" };
        if (contentType is not null)
        {
            headers["Content-Type"] = contentType;
        }

        return headers;
    }

    private static APIGatewayProxyResponse Json<T>(int status, T body, string contentType = "application/json") => new()
    {
        StatusCode = status,
        Headers = Headers(contentType),
        Body = JsonSerializer.Serialize(body, CatalogJson.Options),
    };

    private static APIGatewayProxyResponse Problem(int status, string title, string traceId) =>
        Json(status, new { type = "about:blank", title, status, traceId }, "application/problem+json");

    private static APIGatewayProxyResponse WithVersion(int status, VersionedMovie movie)
    {
        var response = Json(status, movie.Movie);
        response.Headers["ETag"] = $"\"{movie.Version}\"";
        return response;
    }

    private static string MovieId(APIGatewayProxyRequest request)
    {
        return request.PathParameters?.TryGetValue("movieId", out var id) is true && MovieInputRules.IsId(id)
            ? id! : throw MovieError.Bad("Invalid movie ID.");
    }

    private static string Version(APIGatewayProxyRequest request)
    {
        var value = Header(request, "If-Match") ?? throw new MovieError(428, "Supply the current ETag via If-Match.");
        var tag = value.Trim();
        if (tag.Length != 34 || tag[0] != '"' || tag[^1] != '"' ||
            !Guid.TryParseExact(tag.AsSpan(1, 32), "N", out var version) || tag[1..^1] != version.ToString("N"))
        {
            throw MovieError.Bad("If-Match must contain one quoted strong movie ETag.");
        }

        return tag[1..^1];
    }

    private static MovieInput ReadBody(APIGatewayProxyRequest request)
    {
        var body = request.Body;
        if (string.IsNullOrEmpty(body))
        {
            throw MovieError.Bad("Supply a JSON movie body.");
        }

        var media = Header(request, "Content-Type");
        if (!MediaTypeHeaderValue.TryParse(media, out var type) ||
            !string.Equals(type.MediaType, "application/json", StringComparison.OrdinalIgnoreCase) ||
            (type.CharSet is not null && !string.Equals(type.CharSet.Trim('"'), "utf-8", StringComparison.OrdinalIgnoreCase)))
        {
            throw new MovieError(415, "Use application/json with UTF-8 encoding.");
        }

        if (body.Length > (request.IsBase64Encoded ? (BodyLimit + 2) / 3 * 4 : BodyLimit))
        {
            throw new MovieError(413, "Request body exceeds 128 KiB.");
        }

        try
        {
            var bytes = request.IsBase64Encoded ? Convert.FromBase64String(body) : Encoding.UTF8.GetBytes(body);
            if (bytes.Length > BodyLimit)
            {
                throw new MovieError(413, "Request body exceeds 128 KiB.");
            }

            return JsonSerializer.Deserialize<MovieInput>(bytes, CatalogJson.Options)
                ?? throw MovieError.Bad("Supply a JSON movie object.");
        }
        catch (Exception error) when (error is JsonException or FormatException)
        {
            throw MovieError.Bad("Invalid JSON movie body or missing required fields.");
        }
    }

    private static string? Header(APIGatewayProxyRequest request, string key) =>
        Single(request.Headers, request.MultiValueHeaders, key, StringComparison.OrdinalIgnoreCase);

    private static string? Query(APIGatewayProxyRequest request, string key) =>
        Single(request.QueryStringParameters, request.MultiValueQueryStringParameters, key, StringComparison.Ordinal);

    private static int QueryInt(APIGatewayProxyRequest request, string key, int fallback) =>
        Query(request, key) is not { } value ? fallback
            : int.TryParse(value, NumberStyles.None, CultureInfo.InvariantCulture, out var integer)
                ? integer : throw MovieError.Bad($"Invalid {key}.");

    private static string? Single(IDictionary<string, string>? single, IDictionary<string, IList<string>>? multi,
        string key, StringComparison comparison)
    {
        var values = (multi ?? new Dictionary<string, IList<string>>())
            .Where(item => string.Equals(item.Key, key, comparison)).SelectMany(item => item.Value).Take(2).ToArray();
        if (values.Length == 0 && single is not null)
        {
            values = single.Where(item => string.Equals(item.Key, key, comparison)).Select(item => item.Value).Take(2).ToArray();
        }

        return values.Length < 2 ? values.FirstOrDefault() : throw MovieError.Bad($"Supply only one {key} value.");
    }

    private static Catalog Configure()
    {
        var table = Environment.GetEnvironmentVariable("MOVIES_TABLE");
        if (string.IsNullOrWhiteSpace(table))
        {
            throw new InvalidOperationException("MOVIES_TABLE is required.");
        }

        var local = Environment.GetEnvironmentVariable("DYNAMODB_LOCAL_URL");
        var inSam = Environment.GetEnvironmentVariable("AWS_SAM_LOCAL") == "true";
        var config = new AmazonDynamoDBConfig { MaxErrorRetry = 2 };
        if (inSam)
        {
            if (!Uri.TryCreate(local, UriKind.Absolute, out var endpoint) || endpoint.Scheme != "http"
                || endpoint.UserInfo.Length != 0 || endpoint.PathAndQuery != "/" || endpoint.Fragment.Length != 0)
            {
                throw new InvalidOperationException("SAM Local requires an explicit HTTP DYNAMODB_LOCAL_URL.");
            }

            config.ServiceURL = endpoint.AbsoluteUri;
            config.AuthenticationRegion = "us-east-1";
            return new Catalog(new DynamoCatalog(new AmazonDynamoDBClient("local", "local", config), table));
        }

        if (!string.IsNullOrWhiteSpace(local))
        {
            throw new InvalidOperationException("DYNAMODB_LOCAL_URL is only accepted under SAM Local.");
        }

        return new Catalog(new DynamoCatalog(new AmazonDynamoDBClient(config), table));
    }
}
