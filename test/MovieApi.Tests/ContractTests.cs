using System.Text;
using System.Text.Json;
using Amazon.Lambda.APIGatewayEvents;
using Amazon.Lambda.Core;
using Amazon.Lambda.Serialization.SystemTextJson;
using MovieApi.Http;
using MovieApi.Movies;

namespace MovieApi.Tests;

public sealed class ContractTests
{
    private const string Id = "01J00000000000000000000001";

    [Theory]
    [InlineData("")]
    [InlineData("null")]
    [InlineData("{")]
    [InlineData("""{"title":"Missing arrays","year":2024,"rating":8,"runtime":90}""")]
    [InlineData("""{"title":"Wrong type","year":"2024","rating":8,"runtime":90,"genres":[],"directors":[],"characters":[]}""")]
    [InlineData("""{"title":"Null array","year":2024,"rating":8,"runtime":90,"genres":null,"directors":[],"characters":[]}""")]
    public async Task InvalidBodiesFailBeforeStorage(string body)
    {
        var (functions, context) = WithoutStorage();
        var result = await functions.Create(Request(body), context);
        AssertProblem(result, 400);
        Assert.DoesNotContain("genres", context.Logs.Line, StringComparison.OrdinalIgnoreCase);
    }

    [Fact]
    public async Task RealRestEnvelopeDecodesBase64AndDoesNotLogInput()
    {
        var raw = Convert.ToBase64String(Encoding.UTF8.GetBytes("""{"title":"secret_fixture"}"""));
        var json = $$"""{"httpMethod":"POST","requestContext":{"extendedRequestId":"gateway-fixture"},"multiValueHeaders":{"content-type":["application/json"]},"isBase64Encoded":true,"body":"{{raw}}"}""";
        using var stream = new MemoryStream(Encoding.UTF8.GetBytes(json));
        var request = new DefaultLambdaJsonSerializer().Deserialize<APIGatewayProxyRequest>(stream);
        var (functions, context) = WithoutStorage();
        AssertProblem(await functions.Create(request, context), 400);
        Assert.DoesNotContain("secret_fixture", context.Logs.Line, StringComparison.Ordinal);
        using var entry = JsonDocument.Parse(context.Logs.Line);
        Assert.Equal("gateway-fixture", entry.RootElement.GetProperty("gatewayId").GetString());
        Assert.Equal(context.AwsRequestId, entry.RootElement.GetProperty("traceId").GetString());
    }

    [Fact]
    public async Task DecodedPayloadLimitUsesBytesAndRejectsUnsupportedMedia()
    {
        var (functions, context) = WithoutStorage();
        var request = Request(Convert.ToBase64String(Encoding.UTF8.GetBytes(new string('\u00e9', 65_537))));
        request.IsBase64Encoded = true;
        AssertProblem(await functions.Create(request, context), 413);
        request = Request("{}");
        request.Headers["content-type"] = "text/plain";
        AssertProblem(await functions.Create(request, context), 415);
    }

    [Theory]
    [InlineData(null, 428)]
    [InlineData("*", 400)]
    [InlineData("W/\"4e2dee71211142b4a026634febecbd87\"", 400)]
    [InlineData("\"4e2dee71211142b4a026634febecbd87\", \"4e2dee71211142b4a026634febecbd86\"", 400)]
    public async Task ConditionalEditsRejectMissingOrInvalidTags(string? tag, int status)
    {
        var (functions, context) = WithoutStorage();
        AssertProblem(await functions.Delete(Request(id: Id, tag: tag), context), status);
    }

    [Fact]
    public async Task DuplicateQueryAndHeaderValuesAreNotSilentlyCollapsed()
    {
        var (functions, context) = WithoutStorage();
        var request = Request(id: Id);
        request.MultiValueQueryStringParameters = new Dictionary<string, IList<string>> { ["pageSize"] = new[] { "1", "2" } };
        request.MultiValueHeaders = new Dictionary<string, IList<string>> { ["if-match"] = new[] { "*", "*" } };
        AssertProblem(await functions.List(request, context), 400);
        AssertProblem(await functions.Delete(request, context), 400);
    }

    [Fact]
    public async Task LiveDoesNotResolveStorageAndReadinessDoesNotExposeFailures()
    {
        var (functions, context) = WithoutStorage();
        Assert.Equal(200, (await functions.Live(Request(), context)).StatusCode);
        var ready = await functions.Ready(Request(), context);
        AssertProblem(ready, 503);
        Assert.DoesNotContain("internal_fixture", ready.Body, StringComparison.Ordinal);
        Assert.DoesNotContain("internal_fixture", context.Logs.Line, StringComparison.Ordinal);
    }

    [Fact]
    public async Task ExhaustedLambdaBudgetDoesNotStartStorageWork()
    {
        var (functions, _) = WithoutStorage();
        var context = new TestContext { RemainingTime = TimeSpan.FromMilliseconds(100) };
        AssertProblem(await functions.Get(Request(id: Id), context), 504);
        AssertProblem(await functions.Ready(Request(), context), 503);
        Assert.DoesNotContain("internal_fixture", context.Logs.Line, StringComparison.Ordinal);
    }

    [Fact]
    public void CursorBindsNormalizedFiltersAndRejectsInvalidPositions()
    {
        var query = new MovieQuery(" Drama ", 2020, 2025, 1, null);
        var cursor = query.Encode($"2025#{Id}");
        Assert.Equal($"2025#{Id}", new MovieQuery("drama", 2020, 2025, 100, cursor).After);
        Assert.Throws<MovieError>(() => new MovieQuery(null, 2020, 2025, 50, cursor));
        Assert.Throws<MovieError>(() => new MovieQuery("drama", 2020, 2024, 50, cursor));
        Assert.Throws<MovieError>(() => new MovieQuery("drama", 2020, 2025, 50, query.Encode($"9999#{Id}")));
        Assert.Throws<MovieError>(() => new MovieQuery("drama", 2020, 2025, 50, cursor + "="));
        Assert.Throws<MovieError>(() => new MovieQuery(null, 1000, 9999, 50, new string('A', 1025)));
    }

    internal static APIGatewayProxyRequest Request(string? body = null, string? id = null, string? tag = null)
    {
        var request = new APIGatewayProxyRequest
        {
            Body = body,
            Headers = new Dictionary<string, string> { ["content-type"] = "application/json" },
            PathParameters = id is null ? null : new Dictionary<string, string> { ["movieId"] = id },
        };
        if (tag is not null)
        {
            request.Headers.Add("if-match", tag);
        }

        return request;
    }

    internal static void AssertProblem(APIGatewayProxyResponse response, int status)
    {
        Assert.Equal(status, response.StatusCode);
        Assert.Equal("application/problem+json", response.Headers["Content-Type"]);
        using var body = JsonDocument.Parse(response.Body);
        Assert.Equal(status, body.RootElement.GetProperty("status").GetInt32());
        Assert.Equal(response.Headers["X-Request-Id"], body.RootElement.GetProperty("traceId").GetString());
    }

    private static (Functions, TestContext) WithoutStorage() =>
        (new Functions(() => throw new InvalidOperationException("internal_fixture")), new TestContext());
}

internal sealed class TestContext : ILambdaContext
{
    public string AwsRequestId { get; } = Guid.NewGuid().ToString();
    public IClientContext ClientContext => throw new NotSupportedException();
    public string FunctionName => "test";
    public string FunctionVersion => "1";
    public ICognitoIdentity Identity => throw new NotSupportedException();
    public string InvokedFunctionArn => "test";
    public CapturedLogger Logs { get; } = new();
    public ILambdaLogger Logger => Logs;
    public string LogGroupName => "test";
    public string LogStreamName => "test";
    public int MemoryLimitInMB => 512;
    public TimeSpan RemainingTime { get; init; } = TimeSpan.FromSeconds(10);
}

internal sealed class CapturedLogger : ILambdaLogger
{
    public string Line { get; private set; } = "";
    public void Log(string message) => Line = message;
    public void LogLine(string message) => Line = message;
}
