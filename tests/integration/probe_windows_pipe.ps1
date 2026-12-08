#requires -Version 7.2
[CmdletBinding()]
param(
    [Parameter(Mandatory)][string] $EvidencePath,
    [ValidateRange(1, 120)][int] $TimeoutSeconds = 15
)

$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest

if (-not $IsWindows) {
    throw 'This probe requires a native Windows host.'
}

# Keep HTTP framing in .NET: it handles partial pipe reads, Content-Length and
# chunked responses. Every connection, including reconnects, goes to this pipe.
Add-Type -TypeDefinition @'
using System;
using System.IO;
using System.IO.Pipes;
using System.Net.Http;
using System.Threading;
using System.Threading.Tasks;

public static class DockerPipeProbe
{
    private static async ValueTask<Stream> Connect(
        SocketsHttpConnectionContext context, CancellationToken cancellation)
    {
        var pipe = new NamedPipeClientStream(
            ".", "docker_engine", PipeDirection.InOut, PipeOptions.Asynchronous);
        try
        {
            await pipe.ConnectAsync(cancellation).ConfigureAwait(false);
            return pipe;
        }
        catch
        {
            pipe.Dispose();
            throw;
        }
    }

    public static HttpClient Open(int timeoutSeconds)
    {
        var handler = new SocketsHttpHandler {
            UseProxy = false,
            AllowAutoRedirect = false,
            ConnectCallback = Connect
        };
        return new HttpClient(handler) {
            BaseAddress = new Uri("http://localhost/"),
            Timeout = TimeSpan.FromSeconds(timeoutSeconds),
            MaxResponseContentBufferSize = 65536
        };
    }
}
'@

function Read-PipeResponse([System.Net.Http.HttpClient] $Client, [string] $Path) {
    # ResponseContentRead applies the timeout to headers and the entire body.
    $response = $Client.GetAsync(
        $Path, [System.Net.Http.HttpCompletionOption]::ResponseContentRead
    ).GetAwaiter().GetResult()
    try {
        if ([int]$response.StatusCode -ne 200) {
            throw "Docker Engine GET $Path returned HTTP $([int]$response.StatusCode)."
        }
        return $response.Content.ReadAsStringAsync().GetAwaiter().GetResult()
    } finally {
        $response.Dispose()
    }
}

$client = [DockerPipeProbe]::Open($TimeoutSeconds)
try {
    $ping = (Read-PipeResponse $client '/_ping').Trim()
    if ($ping -cne 'OK') {
        throw 'The Docker Engine ping body did not match OK.'
    }
    $version = (Read-PipeResponse $client '/version') | ConvertFrom-Json
    if ($version.Os -cne 'windows') {
        throw 'The Docker Engine /version response must identify a Windows daemon.'
    }
    if ($version.Version -notmatch '^[0-9]+\.[0-9]+\.[0-9]+[A-Za-z0-9.+_-]*$' -or
        $version.ApiVersion -notmatch '^[0-9]+\.[0-9]+$') {
        throw 'The Docker Engine published an invalid engine or API version.'
    }
} finally {
    $client.Dispose()
}

$evidence = [ordered]@{
    endpoint       = 'npipe:////./pipe/docker_engine'
    ping           = $ping
    os             = $version.Os
    engine_version = $version.Version
    api_version    = $version.ApiVersion
}
$file = [IO.Path]::GetFullPath($EvidencePath)
[void][IO.Directory]::CreateDirectory([IO.Path]::GetDirectoryName($file))
[IO.File]::WriteAllText($file, ($evidence | ConvertTo-Json) + [Environment]::NewLine)
Write-Host "Named Pipe round trips succeeded: Windows Engine $($evidence.engine_version), API $($evidence.api_version)."
