using System.Diagnostics;
using System.Net;
using System.Text.Json;
using Amazon.DynamoDBv2;
using Amazon.DynamoDBv2.Model;
using Amazon.Lambda.APIGatewayEvents;
using DotNet.Testcontainers.Builders;
using DotNet.Testcontainers.Containers;
using MovieApi.Http;
using MovieApi.Movies;
using MovieApi.Storage;
using Xunit.Abstractions;
using static MovieApi.Tests.ContractTests;

namespace MovieApi.Tests;

[Trait("Category", "Integration")]
public sealed class LocalCatalogTests(DynamoFixture fixture, ITestOutputHelper output) : IClassFixture<DynamoFixture>
{
    [Fact]
    public async Task PublishedCreateExampleRoundTripsWithItsActorAndDirectorIdentity()
    {
        using var database = await fixture.Open();
        var functions = new Functions(() => database.Catalog);
        var context = new TestContext();
        var seed = await File.ReadAllTextAsync(Path.Combine(AppContext.BaseDirectory, "Fixtures", "local-seed.json"));
        var expected = Read<MovieInput>(seed);
        var request = Request(seed);
        request.RequestContext = new APIGatewayProxyRequest.ProxyRequestContext
        {
            DomainName = "fixture.execute-api.us-east-1.amazonaws.com",
            Stage = "dev",
        };
        var create = await functions.Create(request, context);
        Assert.Equal(201, create.StatusCode);
        var actual = Read<MovieDetails>(create.Body);
        Assert.Equal($"/dev/movies/{actual.MovieId}", create.Headers["Location"]);
        Assert.Equal(expected.Title, actual.Title);
        Assert.Equal(expected.Genres.Select(genre => genre.Name), actual.Genres.Select(genre => genre.Name));
        Assert.Equal(Assert.Single(actual.Directors), Assert.Single(actual.Characters).Actor);
        Assert.Equal(create.Body, (await functions.Get(Request(id: actual.MovieId), context)).Body);
    }

    [Fact]
    public async Task HttpLifecyclePreservesCreditIdentityAndUpdatesProjectionsAtomically()
    {
        using var database = await fixture.Open();
        var functions = new Functions(() => database.Catalog);
        var context = new TestContext();
        Assert.Equal(200, (await functions.Ready(Request(), context)).StatusCode);
        var response = await functions.Create(Request("""
            {"title":"Last Show","year":2024,"runtime":104,"rating":8.2,"genres":[{"name":"Drama"}],
             "directors":[{"ref":"sam"}],"characters":[{"name":"Jo","role":"Lead","actor":{"name":"Sam Lee","key":"sam"}},
             {"name":"Maya","role":"Support","actor":{"ref":"sam"}}]}
            """), context);
        Assert.Equal(201, response.StatusCode);
        var movie = Read<MovieDetails>(response.Body);
        var initialTag = response.Headers["ETag"];
        Assert.Equal($"/movies/{movie.MovieId}", response.Headers["Location"]);
        var get = await functions.Get(Request(id: movie.MovieId), context);
        Assert.Equal(response.Body, get.Body);
        Assert.Equal(initialTag, get.Headers["ETag"]);
        var directors = Read<Named[]>((await functions.Directors(Request(id: movie.MovieId), context)).Body);
        var characters = Read<Credit[]>((await functions.Characters(Request(id: movie.MovieId), context)).Body);
        Assert.Equal(["Jo", "Maya"], characters.Select(credit => credit.Name));
        Assert.All(characters, credit => Assert.Equal(Assert.Single(directors), credit.Actor));
        var list = Request();
        list.QueryStringParameters = new Dictionary<string, string> { ["genre"] = " drama " };
        Assert.Single(Read<MoviePage>((await functions.List(list, context)).Body).Items);

        var payload = DynamoCatalog.Write(Input("Changed", 2025, [new(Name: "Mystery")], [new(Id: directors[0].Id)],
            [new("Jo", "Lead", new(Id: directors[0].Id), characters[0].Id)]));
        var update = await functions.Replace(Request(payload, movie.MovieId, initialTag), context);
        Assert.Equal(200, update.StatusCode);
        Assert.NotEqual(initialTag, update.Headers["ETag"]);
        Assert.Equal(characters[0].Id, Assert.Single(Read<MovieDetails>(update.Body).Characters).Id);
        Assert.Empty(Read<MoviePage>((await functions.List(list, context)).Body).Items);
        AssertProblem(await functions.Replace(Request(payload, movie.MovieId, initialTag), context), 412);
        var delete = await functions.Delete(Request(id: movie.MovieId, tag: update.Headers["ETag"]), context);
        Assert.Equal(204, delete.StatusCode);
        Assert.True(string.IsNullOrEmpty(delete.Body));
        AssertProblem(await functions.Get(Request(id: movie.MovieId), context), 404);
        Assert.Empty((await database.Catalog.List(new("Mystery", 1000, 9999, 50, null), default)).Items);
        Assert.Empty((await database.Catalog.List(new(null, 1000, 9999, 50, null), default)).Items);

        var reference = await database.Catalog.Save(Input("Still Here", 2024,
            [new(Id: movie.Genres[0].Id)], [new(Id: directors[0].Id)]), null, null, default);
        Assert.Equal(directors[0], Assert.Single(reference.Movie.Directors));
        var foreignCredit = Input("Foreign Credit", 2024, characters: [new("Jo", "Lead", new(Name: "New Actor"), characters[0].Id)]);
        await Error(400, () => database.Catalog.Save(foreignCredit, reference.Movie.MovieId, reference.Version, default));
    }

    [Fact]
    public async Task TiedYearsPageByIdWithOmittedFinalCursor()
    {
        using var database = await fixture.Open();
        var ids = new List<string>();
        for (var index = 0; index < 3; index++)
        {
            var movie = await database.Catalog.Save(Input($"Movie {index}", 2024, [new(Name: "Drama")]), null, null, default);
            ids.Add(movie.Movie.MovieId);
        }

        await database.Catalog.Save(Input("Outside range", 2023, [new(Name: "Drama")]), null, null, default);
        var first = await database.Catalog.List(new("Drama", 2024, 2024, 2, null), default);
        Assert.NotNull(first.NextCursor);
        var last = await database.Catalog.List(new(" drama", 2024, 2024, 2, first.NextCursor), default);
        Assert.Null(last.NextCursor);
        Assert.DoesNotContain("nextCursor", DynamoCatalog.Write(last), StringComparison.Ordinal);
        Assert.Equal(ids.Order(StringComparer.Ordinal), first.Items.Concat(last.Items).Select(movie => movie.MovieId));
    }

    [Fact]
    public async Task DuplicateNormalizedGenreAndDirectorLinksDoNotLeaveOrphanReferences()
    {
        using var database = await fixture.Open();
        var duplicateGenre = Input("No insert", 2024, [new(Name: " Drama "), new(Name: "drama")]);
        await Error(400, () => database.Catalog.Save(duplicateGenre, null, null, default));
        var duplicateDirector = Input("No insert", 2024, [new(Name: "Drama")],
            [new(Name: "Sam Lee", Key: "sam"), new(Ref: "sam")]);
        await Error(400, () => database.Catalog.Save(duplicateDirector, null, null, default));
        Assert.Empty(await database.Store.ReadReferences([RowKey.GenreName("Drama")], default));
        Assert.Empty((await database.Catalog.List(new(null, 1000, 9999, 50, null), default)).Items);
    }

    [Fact]
    public async Task WorstCaseReplacementFitsAndDistinctTargetsAreCoalesced()
    {
        using var database = await fixture.Open();
        MovieInput LargeInput(int year, string prefix) => Input(new string('\u2605', 200), year,
            Enumerable.Range(0, 10).Select(index => new GenreInput(Name: prefix + index + new string('\u2605', 75))).ToArray(),
            characters: Enumerable.Range(0, 30).Select(_ => new CreditInput(new string('\u2605', 150),
                new string('\u2605', 100), new PersonInput(Name: new string('\u2605', 150)))).ToArray());
        var initial = await database.Catalog.Save(LargeInput(2023, "old"), null, null, default);
        var next = await database.Catalog.Save(LargeInput(2024, "new"), initial.Movie.MovieId, initial.Version, default);
        Assert.Equal(73, database.Client.LastActionCount);
        Assert.Equal(30, next.Movie.Characters.Length);
        var input = LargeInput(2024, "new") with { Directors = [new(Name: "Over budget")] };
        await Error(400, () => database.Catalog.Save(input, next.Movie.MovieId, next.Version, default));
        Assert.Empty((await database.Catalog.List(new(null, 2023, 2023, 100, null), default)).Items);
        Assert.Single((await database.Catalog.List(new(null, 2024, 2024, 100, null), default)).Items);

        var sameKeys = await database.Catalog.Save(LargeInput(2024, "new"), next.Movie.MovieId, next.Version, default);
        Assert.Equal(42, database.Client.LastActionCount);
        Assert.Equal(next.Movie.Genres, sameKeys.Movie.Genres);
        Assert.Single((await database.Catalog.List(new("new0" + new string('\u2605', 75), 2024, 2024, 100, null), default)).Items);
    }

    [Fact]
    public async Task SameVersionRaceHasOneWinnerAndUniqueConstraintRollsBack()
    {
        using var database = await fixture.Open();
        var created = await database.Catalog.Save(Input("Seed", 2024), null, null, default);
        async Task<int> Attempt(string title)
        {
            try
            {
                await database.Catalog.Save(Input(title, 2024), created.Movie.MovieId, created.Version, default);
                return 200;
            }
            catch (MovieError error)
            {
                return error.Status;
            }
        }

        var outcomes = await Task.WhenAll(Attempt("First"), Attempt("Second"));
        Assert.Single(outcomes, status => status == 200);
        Assert.Single(outcomes, status => status is 412 or 503);
        var current = await database.Catalog.Get(created.Movie.MovieId, default);
        await Error(412, () => database.Catalog.Delete(current.Movie.MovieId, created.Version, default));
        var movieKey = RowKey.Movie(current.Movie.MovieId);
        await Error(412, () => database.Store.Commit([new(movieKey, null, Expected: created.Version)], default));
        await Error(404, () => database.Store.Commit(
            [new(RowKey.Movie(MovieInputRules.NewId()), null, Expected: current.Version)], default));
        Assert.Single((await database.Catalog.List(new(null, 1000, 9999, 50, null), default)).Items);

        // Force two commits that both planned the same unseen normalized genre.
        var key = RowKey.GenreName("drama");
        var first = new Change(key, DynamoCatalog.Write(new Named(MovieInputRules.NewId(), "Drama")), MustBeNew: true);
        var second = first with { Data = DynamoCatalog.Write(new Named(MovieInputRules.NewId(), "DRAMA")) };
        var orphan = RowKey.Person(MovieInputRules.NewId());
        await database.Store.Commit([first], default);
        await Error(409, () => database.Store.Commit([new(orphan, first.Data), second], default));
        var rows = await database.Store.ReadReferences([key, orphan], default);
        Assert.Equal("Drama", Assert.Single(rows).Value.Name);
        Assert.False(rows.ContainsKey(orphan));
    }

    [BenchmarkFact]
    [Trait("Workload", "Benchmark")]
    public async Task MeasureLocalWriteAndGenrePage()
    {
        using var database = await fixture.Open();
        const int seed = 120, warmup = 10, samples = 50;
        for (var index = 0; index < seed; index++)
        {
            await database.Catalog.Save(Input($"Fixture {index}", 2020 + index % 5, [new(Name: "Drama")]), null, null, default);
        }

        var query = new MovieQuery("Drama", 2020, 2024, 50, null);
        await Measure("genre page", async () => Assert.Equal(50, (await database.Catalog.List(query, default)).Items.Count));
        await Measure("catalog create", async () =>
            await database.Catalog.Save(Input("Write sample", 2024, [new(Name: "Drama")]), null, null, default));

        async Task Measure(string name, Func<Task> run)
        {
            for (var index = 0; index < warmup; index++)
            {
                await run();
            }

            var data = new double[samples];
            database.Client.StartMeasurement();
            for (var index = 0; index < samples; index++)
            {
                var start = Stopwatch.GetTimestamp();
                await run();
                data[index] = Stopwatch.GetElapsedTime(start).TotalMilliseconds;
            }

            Array.Sort(data);
            double Percentile(double p) => data[(int)Math.Ceiling(p * samples) - 1];
            output.WriteLine(FormattableString.Invariant(
                $"Local only, {name}, seed={seed}, warmup={warmup}, n={samples}, p50={Percentile(.50):F2}ms, p95={Percentile(.95):F2}ms, p99={Percentile(.99):F2}ms, req/s={samples / data.Sum() * 1000:F1}, calls={database.Client.Calls}, emulator CU={database.Client.Capacity:F1}"));
        }
    }

    private static MovieInput Input(string title, int year, GenreInput[]? genres = null,
        PersonInput[]? directors = null, CreditInput[]? characters = null) =>
        new() { Title = title, Year = year, Runtime = 100, Rating = 8, Genres = genres ?? [], Directors = directors ?? [], Characters = characters ?? [] };

    private static T Read<T>(string body) => JsonSerializer.Deserialize<T>(body, CatalogJson.Options)!;

    private static async Task Error(int status, Func<Task> action) =>
        Assert.Equal(status, (await Assert.ThrowsAsync<MovieError>(action)).Status);
}

public sealed class DynamoFixture : IAsyncLifetime
{
    private readonly IContainer container = new ContainerBuilder(
        "amazon/dynamodb-local:3.3.0@sha256:d89f8fcc6b1a39cb35976c248ed42a28c66ae00dc043099210f5571e42648ab4")
        .WithPortBinding(8000, true)
        .WithCommand("-jar", "DynamoDBLocal.jar", "-inMemory", "-sharedDb")
        .WithWaitStrategy(Wait.ForUnixContainer().UntilHttpRequestIsSucceeded(
            wait => wait.ForPort(8000).ForStatusCodeMatching(status => status is HttpStatusCode.OK or HttpStatusCode.BadRequest),
            options => options.WithTimeout(TimeSpan.FromSeconds(30))))
        .Build();

    public Task InitializeAsync() => container.StartAsync();
    public Task DisposeAsync() => container.DisposeAsync().AsTask();

    internal async Task<LocalDb> Open()
    {
        var endpoint = new UriBuilder("http", container.Hostname, container.GetMappedPublicPort(8000)).Uri;
        var client = new MeasuredDynamoClient(endpoint.AbsoluteUri);
        var table = $"movies-{Guid.NewGuid():N}";
        try
        {
            await client.CreateTableAsync(new CreateTableRequest
            {
                TableName = table,
                BillingMode = BillingMode.PAY_PER_REQUEST,
                AttributeDefinitions = [new("PK", ScalarAttributeType.S), new("SK", ScalarAttributeType.S)],
                KeySchema = [new("PK", KeyType.HASH), new("SK", KeyType.RANGE)],
            });
            return new LocalDb(client, new DynamoCatalog(client, table));
        }
        catch
        {
            client.Dispose();
            throw;
        }
    }
}

internal sealed class BenchmarkFactAttribute : FactAttribute
{
    public BenchmarkFactAttribute()
    {
        if (Environment.GetEnvironmentVariable("MOVIE_BENCHMARK") != "1")
        {
            Skip = "Set MOVIE_BENCHMARK=1 to run the local benchmark.";
        }
    }
}

internal sealed class LocalDb(MeasuredDynamoClient client, DynamoCatalog store) : IDisposable
{
    public MeasuredDynamoClient Client { get; } = client;
    public DynamoCatalog Store { get; } = store;
    public Catalog Catalog { get; } = new(store);
    public void Dispose() => Client.Dispose();
}

internal sealed class MeasuredDynamoClient(string url)
    : AmazonDynamoDBClient("local", "local", new AmazonDynamoDBConfig { ServiceURL = url, AuthenticationRegion = "us-east-1" })
{
    public int LastActionCount { get; private set; }
    public int Calls { get; private set; }
    public double Capacity { get; private set; }
    private bool measure;

    public void StartMeasurement() => (measure, Calls, Capacity) = (true, 0, 0);

    public override async Task<QueryResponse> QueryAsync(QueryRequest request, CancellationToken cancellationToken = default)
    {
        if (measure) request.ReturnConsumedCapacity = ReturnConsumedCapacity.TOTAL;
        var response = await base.QueryAsync(request, cancellationToken);
        Count(response.ConsumedCapacity?.CapacityUnits ?? 0);
        return response;
    }

    public override async Task<BatchGetItemResponse> BatchGetItemAsync(BatchGetItemRequest request, CancellationToken cancellationToken = default)
    {
        if (measure) request.ReturnConsumedCapacity = ReturnConsumedCapacity.TOTAL;
        var response = await base.BatchGetItemAsync(request, cancellationToken);
        Count(response.ConsumedCapacity?.Sum(entry => entry.CapacityUnits ?? 0) ?? 0);
        return response;
    }

    public override async Task<TransactWriteItemsResponse> TransactWriteItemsAsync(TransactWriteItemsRequest request,
        CancellationToken cancellationToken = default)
    {
        LastActionCount = request.TransactItems.Count;
        if (measure) request.ReturnConsumedCapacity = ReturnConsumedCapacity.TOTAL;
        var response = await base.TransactWriteItemsAsync(request, cancellationToken);
        Count(response.ConsumedCapacity?.Sum(entry => entry.CapacityUnits ?? 0) ?? 0);
        return response;
    }

    private void Count(double capacity)
    {
        if (measure)
        {
            Calls++;
            Capacity += capacity;
        }
    }
}
