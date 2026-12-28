using System.Globalization;
using System.Text.Json;

namespace MovieApi.Movies;

internal sealed record MovieQuery
{
    public string Partition { get; }
    public string From { get; }
    public string Through { get; }
    public int PageSize { get; }
    public string? After { get; }

    public MovieQuery(string? genre, int minYear, int maxYear, int pageSize, string? cursor)
    {
        if ((genre is not null && !MovieInputRules.Text(genre, 80)) || minYear < 1000 ||
            maxYear > 9999 || minYear > maxYear || pageSize is < 1 or > 100)
        {
            throw MovieError.Bad("Invalid genre, year range or page size.");
        }

        Partition = genre is null ? "CATALOG" : $"GENRE#{MovieInputRules.NormalizedGenre(genre)}";
        From = minYear.ToString("D4", CultureInfo.InvariantCulture) + "#";
        Through = maxYear.ToString("D4", CultureInfo.InvariantCulture) + "#~";
        PageSize = pageSize;
        After = cursor is null ? null : Decode(cursor);
    }

    public string Encode(string sortKey) => Convert.ToBase64String(JsonSerializer.SerializeToUtf8Bytes(
        new Position(Partition, From, Through, sortKey), CatalogJson.Options))
        .TrimEnd('=').Replace('+', '-').Replace('/', '_');

    private string Decode(string cursor)
    {
        if (cursor.Length is 0 or > 1024)
        {
            throw MovieError.Bad("Invalid cursor.");
        }

        Position? position;
        try
        {
            var base64 = cursor.Replace('-', '+').Replace('_', '/');
            var bytes = Convert.FromBase64String(base64.PadRight((base64.Length + 3) / 4 * 4, '='));
            position = JsonSerializer.Deserialize<Position>(bytes, CatalogJson.Options);
        }
        catch (Exception error) when (error is JsonException or FormatException)
        {
            throw MovieError.Bad("Invalid cursor.");
        }

        if (position is null || position.Partition != Partition || position.From != From || position.Through != Through ||
            position.Key is not { Length: 31 } key || key[4] != '#' || !MovieInputRules.IsId(key[5..]) ||
            !int.TryParse(key.AsSpan(0, 4), NumberStyles.None, CultureInfo.InvariantCulture, out _) ||
            string.CompareOrdinal(key, From) < 0 || string.CompareOrdinal(key, Through) > 0 || Encode(key) != cursor)
        {
            throw MovieError.Bad("Cursor does not match the movie filters.");
        }

        return key;
    }

    private sealed record Position(string Partition, string From, string Through, string Key);
}
