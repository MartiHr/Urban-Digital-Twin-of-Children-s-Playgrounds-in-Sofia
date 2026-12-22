using System.Net;
using System.Net.Http.Json;
using System.Text.Json;

namespace PlaygroundTwin.Api.Tests;

public sealed class ApiFixture : IAsyncLifetime
{
    private readonly string _baseUrl =
        (Environment.GetEnvironmentVariable("API_BASE_URL") ?? "http://localhost:8080").TrimEnd('/');

    public HttpClient Client { get; private set; } = null!;

    public async Task InitializeAsync()
    {
        Client = new HttpClient
        {
            BaseAddress = new Uri(_baseUrl),
            Timeout = TimeSpan.FromSeconds(120),
        };

        Exception? lastError = null;
        for (var attempt = 0; attempt < 60; attempt++)
        {
            try
            {
                using var response = await Client.GetAsync("/api/health");
                if (response.IsSuccessStatusCode)
                {
                    return;
                }
                lastError = new HttpRequestException(
                    $"Health check returned {(int)response.StatusCode}."
                );
            }
            catch (Exception error)
            {
                lastError = error;
            }
            await Task.Delay(1000);
        }

        throw new InvalidOperationException($"API at {_baseUrl} did not become healthy.", lastError);
    }

    public Task DisposeAsync()
    {
        Client.Dispose();
        return Task.CompletedTask;
    }
}

internal static class ApiExtensions
{
    public static async Task<JsonElement> GetJsonAsync(
        this HttpClient client,
        string path,
        HttpStatusCode expectedStatus = HttpStatusCode.OK
    )
    {
        using var response = await client.GetAsync(path);
        var body = await response.Content.ReadAsStringAsync();
        Assert.Equal(expectedStatus, response.StatusCode);
        using var document = JsonDocument.Parse(body);
        return document.RootElement.Clone();
    }

    public static async Task<(HttpStatusCode Status, JsonElement Body)> PostJsonAsync(
        this HttpClient client,
        string path,
        object payload
    )
    {
        using var response = await client.PostAsJsonAsync(path, payload);
        var body = await response.Content.ReadAsStringAsync();
        if (string.IsNullOrWhiteSpace(body))
        {
            return (response.StatusCode, default);
        }
        using var document = JsonDocument.Parse(body);
        return (response.StatusCode, document.RootElement.Clone());
    }

    public static async Task<JsonElement> PostOkAsync(
        this HttpClient client,
        string path,
        object payload
    )
    {
        var (status, body) = await client.PostJsonAsync(path, payload);
        Assert.Equal(HttpStatusCode.OK, status);
        return body;
    }
}

internal static class JsonAssert
{
    public static void Equivalent(JsonElement expected, JsonElement actual, string path = "$")
    {
        Assert.True(
            expected.ValueKind == actual.ValueKind,
            $"{path}: expected kind {expected.ValueKind}, got {actual.ValueKind}"
        );
        switch (expected.ValueKind)
        {
            case JsonValueKind.Object:
            {
                var expectedProperties = expected
                    .EnumerateObject()
                    .ToDictionary(property => property.Name, property => property.Value);
                var actualProperties = actual
                    .EnumerateObject()
                    .ToDictionary(property => property.Name, property => property.Value);
                Assert.Equal(
                    expectedProperties.Keys.OrderBy(key => key, StringComparer.Ordinal),
                    actualProperties.Keys.OrderBy(key => key, StringComparer.Ordinal)
                );
                foreach (var (key, value) in expectedProperties)
                {
                    if (key == "timeStamp")
                    {
                        continue;
                    }
                    Equivalent(value, actualProperties[key], $"{path}.{key}");
                }
                break;
            }
            case JsonValueKind.Array:
                Assert.Equal(expected.GetArrayLength(), actual.GetArrayLength());
                for (var index = 0; index < expected.GetArrayLength(); index++)
                {
                    Equivalent(expected[index], actual[index], $"{path}[{index}]");
                }
                break;
            case JsonValueKind.Number:
            {
                var expectedNumber = expected.GetDouble();
                var actualNumber = actual.GetDouble();
                var tolerance = 1e-6 * Math.Max(1.0, Math.Abs(expectedNumber));
                Assert.True(
                    Math.Abs(expectedNumber - actualNumber) <= tolerance,
                    $"{path}: expected {expectedNumber}, got {actualNumber}"
                );
                break;
            }
            case JsonValueKind.String:
                Assert.Equal(expected.GetString(), actual.GetString());
                break;
            case JsonValueKind.True:
            case JsonValueKind.False:
                Assert.Equal(expected.GetBoolean(), actual.GetBoolean());
                break;
            case JsonValueKind.Null:
                break;
        }
    }
}
