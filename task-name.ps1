function Get-PhoneTaskName([string]$ProfilePath) {
    $path = [IO.Path]::GetFullPath($ProfilePath).ToLowerInvariant()
    $digest = [Security.Cryptography.SHA256]::HashData([Text.Encoding]::UTF8.GetBytes($path))
    return 'PhoneAssistant-' + [Convert]::ToHexString($digest).Substring(0,12)
}
