using System.Text.Json;
using System.Text.Json.Serialization;

namespace MovieApi.Movies;

internal sealed record MovieInput
{
    public required string Title { get; init; }
    public required int Year { get; init; }
    public required int Runtime { get; init; }
    public required double Rating { get; init; }
    public required GenreInput[] Genres { get; init; }
    public required PersonInput[] Directors { get; init; }
    public required CreditInput[] Characters { get; init; }
}

internal sealed record GenreInput(string? Id = null, string? Name = null);
internal sealed record PersonInput(string? Id = null, string? Name = null, string? Key = null, string? Ref = null);
internal sealed record CreditInput(string Name, string Role, PersonInput Actor, string? Id = null);
internal sealed record Named(string Id, string Name);
internal sealed record Credit(string Id, string Name, string Role, Named Actor);
internal sealed record MovieDetails(string MovieId, string Title, int Year, int Runtime, double Rating,
    Named[] Genres, Named[] Directors, Credit[] Characters)
{
    public MovieSummary ToSummary() => new(MovieId, Title, Year, Runtime, Rating);
}

internal sealed record MovieSummary(string MovieId, string Title, int Year, int Runtime, double Rating);
internal sealed record MoviePage(IReadOnlyList<MovieSummary> Items,
    [property: JsonIgnore(Condition = JsonIgnoreCondition.WhenWritingNull)] string? NextCursor);
internal sealed record VersionedMovie(MovieDetails Movie, string Version);

internal static class CatalogJson
{
    internal static readonly JsonSerializerOptions Options = new(JsonSerializerDefaults.Web)
    {
        NumberHandling = JsonNumberHandling.Strict,
        MaxDepth = 16,
        RespectNullableAnnotations = true,
        UnmappedMemberHandling = JsonUnmappedMemberHandling.Disallow,
    };
}

internal sealed class MovieError(int status, string message) : Exception(message)
{
    public int Status { get; } = status;
    public static MovieError Bad(string message) => new(400, message);
    public static MovieError Missing() => new(404, "Movie not found.");
    public static MovieError Stale() => new(412, "The movie has changed. Retrieve its current ETag.");
    public static MovieError Conflict() => new(409, "A concurrent write created the same reference. Reload before retrying.");
    public static MovieError Unavailable() => new(503, "Movie storage is temporarily unavailable.");
}
