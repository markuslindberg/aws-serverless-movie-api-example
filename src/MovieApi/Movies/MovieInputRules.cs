namespace MovieApi.Movies;

internal static class MovieInputRules
{
    internal static string NormalizedGenre(string name) => name.Trim().ToUpperInvariant();
    internal static string NewId() => Ulid.NewUlid().ToString();

    internal static bool IsId(string? value) => value is { Length: 26 } && Ulid.TryParse(value, out var id)
        && string.Equals(id.ToString(), value, StringComparison.Ordinal);

    internal static bool Text(string? value, int max) =>
        !string.IsNullOrWhiteSpace(value) && value.Length <= max;

    public static void Validate(MovieInput input, MovieDetails? previous)
    {
        if (!Text(input.Title, 200) || input.Year is < 1000 or > 9999 || input.Runtime is < 1 or > 1440 ||
            !double.IsFinite(input.Rating) || input.Rating is < 0 or > 10)
        {
            throw MovieError.Bad("Invalid title, year, runtime or rating.");
        }

        if (input.Genres is not { Length: <= 10 } || input.Directors is not { Length: <= 30 } ||
            input.Characters is not { Length: <= 40 } ||
            input.Genres.Length + input.Directors.Length + input.Characters.Length > 40)
        {
            throw MovieError.Bad("Supply all three arrays and no more than 40 links, including up to 10 genres and 30 directors.");
        }

        foreach (var genre in input.Genres)
        {
            if (genre is not ({ Id: not null, Name: null } or { Id: null, Name: not null })
                || !(genre.Id is null ? Text(genre.Name, 80) : IsId(genre.Id)))
            {
                throw MovieError.Bad("Supply a genre ID or a name up to 80 characters.");
            }
        }

        var existingCredits = previous?.Characters.Select(credit => credit.Id).ToHashSet(StringComparer.Ordinal) ?? [];
        var retained = new HashSet<string>(StringComparer.Ordinal);
        foreach (var credit in input.Characters)
        {
            if (credit is null || !Text(credit.Name, 150) || !Text(credit.Role, 100) || credit.Actor is null)
            {
                throw MovieError.Bad("Supply a character name, role and actor.");
            }

            if (credit.Id is not null && (!existingCredits.Contains(credit.Id) || !retained.Add(credit.Id)))
            {
                throw MovieError.Bad("Credit IDs must belong to this movie and may appear only once.");
            }
        }

        var people = People(input).ToArray();
        var keys = new HashSet<string>(StringComparer.Ordinal);
        foreach (var person in people)
        {
            var valid = person switch
            {
                { Id: not null, Name: null, Key: null, Ref: null } => IsId(person.Id),
                { Id: null, Name: null, Key: null, Ref: not null } => Text(person.Ref, 50),
                { Id: null, Name: not null, Ref: null } => Text(person.Name, 150) &&
                    (person.Key is null || (Text(person.Key, 50) && keys.Add(person.Key))),
                _ => false,
            };
            if (!valid)
            {
                throw MovieError.Bad("Supply a person ID, a name with an optional unique local key, or a local ref.");
            }
        }

        if (people.Any(person => person.Ref is not null && !keys.Contains(person.Ref)))
        {
            throw MovieError.Bad("A local person ref does not resolve in this request.");
        }
    }

    internal static IEnumerable<PersonInput> People(MovieInput input) =>
        input.Directors.Concat(input.Characters.Select(credit => credit.Actor));
}
