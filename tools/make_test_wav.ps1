# Creates test_call.wav with Windows speech synthesis for Ctrl+Shift+T.
param(
    [Parameter(Mandatory)]
    [string]$OutDir,
    [string]$Text = "This is a gsm-sa test call. The phone and subtitles are working."
)
$ErrorActionPreference = "Stop"
if (-not (Test-Path -LiteralPath $OutDir -PathType Container)) {
    throw "Plugin directory does not exist: $OutDir"
}
Add-Type -AssemblyName System.Speech
$synth = New-Object System.Speech.Synthesis.SpeechSynthesizer
$out = Join-Path $OutDir "test_call.wav"
try {
    $synth.SetOutputToWaveFile($out)
    $synth.Speak($Text)
}
finally {
    $synth.Dispose()
}
"Wrote $out ($((Get-Item $out).Length) bytes)"
