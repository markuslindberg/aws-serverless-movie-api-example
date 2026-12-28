using System.Globalization;
using MovieApi.Storage;

namespace MovieApi.Movies;

internal sealed class Catalog(DynamoCatalog store)
{
    public Task<MoviePage> List(MovieQuery query, CancellationToken token) => store.List(query, token);
    public Task Ready(CancellationToken token) => store.Ready(token);

    public async Task<VersionedMovie> Get(string id, CancellationToken token) =>
        await store.ReadMovie(id, token) ?? throw MovieError.Missing();

    public async Task<VersionedMovie> Save(MovieInput input, string? id, string? expected, CancellationToken token)
    {
        var previous = id is null ? null : await Current(id, expected, token);
        MovieInputRules.Validate(input, previous?.Movie);
        var references = await store.ReadReferences(GetReferenceKeys(input), token);
        var newRows = new List<Change>();
        var movie = Resolve(input, id ?? MovieInputRules.NewId(), references, newRows);
        var version = Guid.NewGuid().ToString("N");
        var changes = new List<Change>
        {
            new(RowKey.Movie(movie.MovieId), DynamoCatalog.Write(movie), version, expected, MustBeNew: id is null),
        };
        changes.AddRange(ProjectionChanges(previous?.Movie, movie));
        changes.AddRange(newRows);
        await store.Commit(changes, token);
        return new VersionedMovie(movie, version);
    }

    public async Task Delete(string id, string expected, CancellationToken token)
    {
        var previous = await Current(id, expected, token);
        var changes = new List<Change> { new(RowKey.Movie(id), null, Expected: expected) };
        changes.AddRange(ProjectionChanges(previous.Movie, null));
        await store.Commit(changes, token);
    }

    private async Task<VersionedMovie> Current(string id, string? expected, CancellationToken token)
    {
        var previous = await Get(id, token);
        return previous.Version == expected ? previous : throw MovieError.Stale();
    }

    private static IEnumerable<RowKey> GetReferenceKeys(MovieInput input) =>
        input.Genres.Select(genre => genre.Id is null ? RowKey.GenreName(genre.Name!) : RowKey.Genre(genre.Id))
            .Concat(MovieInputRules.People(input).Where(person => person.Id is not null).Select(person => RowKey.Person(person.Id!)));

    private static MovieDetails Resolve(MovieInput input, string id, Dictionary<RowKey, Named> references,
        List<Change> newRows)
    {
        var seenGenres = new HashSet<string>(StringComparer.Ordinal);
        var genres = new List<Named>(input.Genres.Length);
        foreach (var genre in input.Genres)
        {
            Named value;
            if (genre.Id is not null)
            {
                value = Existing(RowKey.Genre(genre.Id));
            }
            else
            {
                var name = genre.Name!.Trim();
                var nameKey = RowKey.GenreName(name);
                if (!references.TryGetValue(nameKey, out var existing))
                {
                    existing = Create(name, RowKey.Genre);
                    Add(nameKey, existing);
                }

                value = existing;
            }

            if (!seenGenres.Add(MovieInputRules.NormalizedGenre(value.Name)))
            {
                throw MovieError.Bad("A genre may appear only once.");
            }

            genres.Add(value);
        }

        var local = new Dictionary<string, Named>(StringComparer.Ordinal);
        foreach (var person in MovieInputRules.People(input))
        {
            if (person.Key is not null)
            {
                local.Add(person.Key, Create(person.Name!.Trim(), RowKey.Person));
            }
        }

        var directors = input.Directors.Select(Person).ToArray();
        if (directors.Select(person => person.Id).Distinct(StringComparer.Ordinal).Count() != directors.Length)
        {
            throw MovieError.Bad("A director may appear only once.");
        }

        var characters = input.Characters.Select(credit => new Credit(credit.Id ?? MovieInputRules.NewId(),
            credit.Name.Trim(), credit.Role.Trim(), Person(credit.Actor))).ToArray();
        return new MovieDetails(id, input.Title.Trim(), input.Year, input.Runtime, input.Rating,
            genres.ToArray(), directors, characters);

        Named Existing(RowKey key) => references.TryGetValue(key, out var value)
            ? value : throw MovieError.Bad("An existing person or genre ID was not found.");

        Named Create(string name, Func<string, RowKey> key)
        {
            var value = new Named(MovieInputRules.NewId(), name);
            Add(key(value.Id), value);
            return value;
        }

        void Add(RowKey key, Named value) => newRows.Add(new Change(key, DynamoCatalog.Write(value), MustBeNew: true));

        Named Person(PersonInput person) => person switch
        {
            { Id: not null } => Existing(RowKey.Person(person.Id)),
            { Ref: not null } => local[person.Ref],
            { Key: not null } => local[person.Key],
            _ => Create(person.Name!.Trim(), RowKey.Person),
        };
    }

    private static IEnumerable<Change> ProjectionChanges(MovieDetails? previous, MovieDetails? current)
    {
        var oldKeys = previous is null ? [] : SummaryKeys(previous);
        var newKeys = current is null ? [] : SummaryKeys(current);
        foreach (var removed in oldKeys.Except(newKeys))
        {
            yield return new Change(removed, null);
        }

        if (current is not null)
        {
            var summary = DynamoCatalog.Write(current.ToSummary());
            foreach (var key in newKeys)
            {
                yield return new Change(key, summary);
            }
        }
    }

    private static RowKey[] SummaryKeys(MovieDetails movie)
    {
        var sort = movie.Year.ToString("D4", CultureInfo.InvariantCulture) + "#" + movie.MovieId;
        return [new("CATALOG", sort), .. movie.Genres
            .Select(genre => new RowKey($"GENRE#{MovieInputRules.NormalizedGenre(genre.Name)}", sort))];
    }
}
