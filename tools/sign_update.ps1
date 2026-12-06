param(
    [Parameter(Mandatory = $true)][string]$Thumbprint,
    [Parameter(Mandatory = $true)][string]$Trust,
    [string]$Manifest,
    [string]$Signature
)

$ErrorActionPreference = 'Stop'
if ($Thumbprint -notmatch '^[A-Fa-f0-9]{40,64}$') { throw 'Enter the signing certificate thumbprint.' }
$certificate = Get-Item -LiteralPath "Cert:\CurrentUser\My\$Thumbprint"
$rsa = [System.Security.Cryptography.X509Certificates.RSACertificateExtensions]::GetRSAPrivateKey($certificate)
if ($null -eq $rsa) { throw 'The signing certificate has no available private RSA key.' }
try {
    if ($rsa.KeySize -notin 3072, 4096) { throw 'Use an RSA-3072 or RSA-4096 release key.' }
    $public = $rsa.ExportParameters($false)
    $hash = [System.Security.Cryptography.SHA256]::Create()
    try {
        $key = [Convert]::ToHexString($hash.ComputeHash($public.Modulus)).ToLowerInvariant()
    } finally { $hash.Dispose() }
    $keys = [ordered]@{}
    if (Test-Path -LiteralPath $Trust) {
        (Get-Content -LiteralPath $Trust -Raw | ConvertFrom-Json).PSObject.Properties | ForEach-Object {
            $keys[$_.Name] = $_.Value
        }
    }
    $keys[$key] = @{modulus = [Convert]::ToBase64String($public.Modulus); exponent = [Convert]::ToBase64String($public.Exponent)}
    [IO.File]::WriteAllText($ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($Trust),
        ($keys | ConvertTo-Json -Compress -Depth 4), [Text.UTF8Encoding]::new($false))
    if ($Manifest -or $Signature) {
        if (-not ($Manifest -and $Signature)) { throw 'Supply both Manifest and Signature.' }
        $bytes = [IO.File]::ReadAllBytes((Resolve-Path -LiteralPath $Manifest).Path)
        if (([Text.Encoding]::ASCII.GetString($bytes) | ConvertFrom-Json).key -ne $key) {
            throw 'The manifest names another public key.'
        }
        $signed = $rsa.SignData($bytes, [Security.Cryptography.HashAlgorithmName]::SHA256,
            [Security.Cryptography.RSASignaturePadding]::Pkcs1)
        [IO.File]::WriteAllBytes($ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($Signature), $signed)
    }
    $key
} finally { $rsa.Dispose() }
