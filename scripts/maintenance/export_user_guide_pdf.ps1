# Export docs/guides/user-guide/TUFU_User_Guide_{EN,KM}.docx to PDF with Microsoft Word (keeps Khmer shaping and fonts).
#   powershell -NoProfile -ExecutionPolicy Bypass -File scripts\maintenance\export_user_guide_pdf.ps1
# Paths are passed to Word as plain strings: with a Join-Path result the export hung in our test.
$dir = [string](Resolve-Path (Join-Path $PSScriptRoot "..\..\docs\guides\user-guide"))
foreach ($name in "TUFU_User_Guide_EN", "TUFU_User_Guide_KM") {
    $docx = [string]"$dir\$name.docx"
    $pdf = [string]"$dir\$name.pdf"
    $word = New-Object -ComObject Word.Application
    $word.DisplayAlerts = 0  # no dialogs: a hidden dialog would block the script
    $word.Visible = $false
    $doc = $word.Documents.Open($docx, $false, $true, $false)
    $doc.ExportAsFixedFormat($pdf, 17)  # 17 = wdExportFormatPDF
    $doc.Close($false)
    $word.Quit()
    Write-Host "$pdf written"
}
