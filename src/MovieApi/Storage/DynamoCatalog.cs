using System.Text;
using System.Text.Json;
using Amazon.DynamoDBv2;
using Amazon.DynamoDBv2.Model;
using MovieApi.Movies;

namespace MovieApi.Storage;

internal readonly record struct RowKey(string Partition, string Sort = "DETAIL")
{
    public static RowKey Movie(string id) => new($"MOVIE#{id}");
    public static RowKey Person(string id) => new($"PERSON#{id}");
    public static RowKey Genre(string id) => new($"GENRE_ID#{id}");
    public static RowKey GenreName(string name) => new($"GENRE_NAME#{MovieInputRules.NormalizedGenre(name)}");

    public Dictionary<string, AttributeValue> Attributes() => new()
    {
        ["PK"] = new() { S = Partition },
        ["SK"] = new() { S = Sort },
    };

    public static RowKey From(Dictionary<string, AttributeValue> item) => new(item["PK"].S, item["SK"].S);
}

internal sealed record Change(RowKey Key, string? Data, string? Version = null, string? Expected = null,
    bool MustBeNew = false);

internal sealed class DynamoCatalog(IAmazonDynamoDB client, string table)
{
    public async Task<VersionedMovie?> ReadMovie(string id, CancellationToken token)
    {
        var result = await client.GetItemAsync(new GetItemRequest
        {
            TableName = table,
            Key = RowKey.Movie(id).Attributes(),
            ConsistentRead = true,
        }, token);
        return result.Item is { Count: > 0 } item
            ? new VersionedMovie(Read<MovieDetails>(item["data"].S), item["version"].S) : null;
    }

    public async Task<Dictionary<RowKey, Named>> ReadReferences(IEnumerable<RowKey> keys, CancellationToken token)
    {
        var rows = new Dictionary<RowKey, Named>();
        var pending = keys.Distinct().Select(key => key.Attributes()).ToList();
        for (var attempt = 0; pending.Count != 0; attempt++)
        {
            if (attempt == 4)
            {
                throw MovieError.Unavailable();
            }

            var result = await client.BatchGetItemAsync(new BatchGetItemRequest
            {
                RequestItems = new()
                {
                    [table] = new() { Keys = pending, ConsistentRead = true },
                },
            }, token);

            if (result.Responses?.TryGetValue(table, out var items) == true)
            {
                foreach (var item in items)
                {
                    rows.Add(RowKey.From(item), Read<Named>(item["data"].S));
                }
            }

            pending = result.UnprocessedKeys?.GetValueOrDefault(table)?.Keys ?? [];
            if (pending.Count != 0)
            {
                await Task.Delay(TimeSpan.FromMilliseconds((1 << attempt) * 20 + Random.Shared.Next(20)), token);
            }
        }

        return rows;
    }

    public async Task<MoviePage> List(MovieQuery query, CancellationToken token)
    {
        var response = await client.QueryAsync(new QueryRequest
        {
            TableName = table,
            ConsistentRead = true,
            KeyConditionExpression = "PK = :partition AND SK BETWEEN :from AND :through",
            ExpressionAttributeValues = new()
            {
                [":partition"] = new() { S = query.Partition },
                [":from"] = new() { S = query.From },
                [":through"] = new() { S = query.Through },
            },
            Limit = query.PageSize + 1,
            ExclusiveStartKey = query.After is null ? null : new RowKey(query.Partition, query.After).Attributes(),
        }, token);

        var rows = response.Items ?? [];
        var page = rows.Take(query.PageSize).Select(item => Read<MovieSummary>(item["data"].S)).ToArray();
        var next = rows.Count > query.PageSize ? rows[query.PageSize - 1]["SK"].S
            : response.LastEvaluatedKey?.GetValueOrDefault("SK")?.S;
        return new MoviePage(page, next is null ? null : query.Encode(next));
    }

    public Task Ready(CancellationToken token) => client.GetItemAsync(new GetItemRequest
    {
        TableName = table,
        Key = new RowKey("HEALTH").Attributes(),
    }, token);

    internal static string Write<T>(T value) => JsonSerializer.Serialize(value, CatalogJson.Options);
    private static T Read<T>(string value) => JsonSerializer.Deserialize<T>(value, CatalogJson.Options)
        ?? throw new InvalidOperationException("Stored catalog record was null.");

    internal static void CheckBudget(IReadOnlyList<Change> changes)
    {
        if (changes.Count > 100 || changes.Select(change => change.Key).Distinct().Count() != changes.Count)
        {
            throw new InvalidOperationException("Invalid catalog transaction plan.");
        }

        var bytes = 0;
        foreach (var change in changes)
        {
            // Reserve room for attribute names, SDK structure, version and condition expression.
            var size = 1024 + Encoding.UTF8.GetByteCount(change.Key.Partition)
                + Encoding.UTF8.GetByteCount(change.Key.Sort) + Encoding.UTF8.GetByteCount(change.Data ?? "");
            if (size > 350 * 1024)
            {
                throw new MovieError(413, "A catalog item exceeds the storage budget.");
            }

            bytes += size;
        }

        if (bytes > 3_500_000)
        {
            throw new MovieError(413, "The edit exceeds the storage budget.");
        }
    }

    public async Task Commit(IReadOnlyList<Change> changes, CancellationToken token)
    {
        CheckBudget(changes);
        try
        {
            await client.TransactWriteItemsAsync(new TransactWriteItemsRequest
            {
                ClientRequestToken = Guid.NewGuid().ToString("N"),
                TransactItems = changes.Select(ToAction).ToList(),
            }, token);
        }
        catch (TransactionCanceledException error)
        {
            var reasons = error.CancellationReasons;
            if (reasons is { Count: > 0 })
            {
                for (var index = 0; index < Math.Min(reasons.Count, changes.Count); index++)
                {
                    if (reasons[index]?.Code != "ConditionalCheckFailed")
                    {
                        continue;
                    }

                    var change = changes[index];
                    if (change.Expected is not null)
                    {
                        throw reasons[index].Item is { Count: > 0 } ? MovieError.Stale() : MovieError.Missing();
                    }

                    throw MovieError.Conflict();
                }

                if (reasons.Any(reason => reason?.Code is "TransactionConflict" or "ProvisionedThroughputExceeded" or "ThrottlingError"))
                {
                    throw MovieError.Unavailable();
                }
            }

            throw;
        }
    }

    private TransactWriteItem ToAction(Change change)
    {
        var item = change.Key.Attributes();
        Dictionary<string, AttributeValue>? values = change.Expected is null
            ? null : new() { [":expected"] = new() { S = change.Expected } };
        Dictionary<string, string>? names = change.Expected is null ? null : new() { ["#v"] = "version" };
        var condition = change.Expected is not null ? "#v = :expected" : change.MustBeNew ? "attribute_not_exists(PK)" : null;
        var onFailure = change.Expected is null ? null : ReturnValuesOnConditionCheckFailure.ALL_OLD;
        if (change.Data is null)
        {
            return new TransactWriteItem
            {
                Delete = new Delete
                {
                    TableName = table,
                    Key = item,
                    ConditionExpression = condition,
                    ExpressionAttributeNames = names,
                    ExpressionAttributeValues = values,
                    ReturnValuesOnConditionCheckFailure = onFailure,
                },
            };
        }

        item["data"] = new AttributeValue { S = change.Data };
        if (change.Version is not null)
        {
            item["version"] = new AttributeValue { S = change.Version };
        }

        return new TransactWriteItem
        {
            Put = new Put
            {
                TableName = table,
                Item = item,
                ConditionExpression = condition,
                ExpressionAttributeNames = names,
                ExpressionAttributeValues = values,
                ReturnValuesOnConditionCheckFailure = onFailure,
            },
        };
    }
}
