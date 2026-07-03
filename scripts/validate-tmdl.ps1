param(
    [Parameter(Mandatory=$true)][string]$InputDirectory,
    [Parameter(Mandatory=$true)][string]$OutputDirectory
)
$ErrorActionPreference = "Stop"
python -m pbi_translator translate $InputDirectory --output $OutputDirectory --force-replace-file
if (-not $env:PBI_TRANSLATOR_MICROSOFT_VALIDATOR) {
    throw "Set PBI_TRANSLATOR_MICROSOFT_VALIDATOR to the approved Microsoft TMDL validation command."
}
& $env:PBI_TRANSLATOR_MICROSOFT_VALIDATOR $OutputDirectory
if ($LASTEXITCODE -ne 0) { throw "Microsoft TMDL validation failed." }
