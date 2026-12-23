$files = @("README.md", "README.tr.md", "README.es.md", "README.pt.md", "README.de.md", "README.fr.md", "README.hu.md", "README.pl.md", "README.ru.md", "README.ar.md", "README.zh.md", "README.ja.md")

foreach ($f in $files) {
    $path = "C:\Users\HP\ClipForge\$f"
    if (Test-Path $path) {
        $content = Get-Content $path -Raw
        $content = $content -replace 'version-1\.2\.112-0E1A33', 'version-1.2.113-0E1A33'
        $content = $content -replace 'version-1\.2\.112', 'version-1.2.113'
        $content = $content -replace 'v1\.2\.112/', 'v1.2.113/'
        $content = $content -replace 'SharkyClips-Setup-1\.2\.112\.exe', 'SharkyClips-Setup-1.2.113.exe'
        $content = $content -replace 'alt="Version 1\.2\.112"', 'alt="Version 1.2.113"'
        $content = $content -replace 'alt="Версия 1\.2\.112"', 'alt="Версия 1.2.113"'
        $content = $content -replace 'alt="Versão 1\.2\.112"', 'alt="Versão 1.2.113"'
        $content = $content -replace 'alt="Versie 1\.2\.112"', 'alt="Versie 1.2.113"'
        $content = $content -replace 'alt="Sürüm 1\.2\.112"', 'alt="Sürüm 1.2.113"'
        $content = $content -replace 'alt="バージョン 1\.2\.112"', 'alt="バージョン 1.2.113"'
        $content = $content -replace 'alt="버전 1\.2\.112"', 'alt="버전 1.2.113"'
        $content = $content -replace 'alt="版本 1\.2\.112"', 'alt="版本 1.2.113"'
        $content = $content -replace 'alt="1\.2\.112-es verzió"', 'alt="1.2.113-es verzió"'
        $content = $content -replace 'alt="1\.2\.112"', 'alt="1.2.113"'
        $content = $content -replace 'Wersja-1\.2\.112-0E1A33', 'Wersja-1.2.113-0E1A33'
        $content = $content -replace 'Versi%C3%B3n-1\.2\.112-0E1A33', 'Versi%C3%B3n-1.2.113-0E1A33'
        $content = $content -replace 'Vers%C3%A3o-1\.2\.112-0E1A33', 'Vers%C3%A3o-1.2.113-0E1A33'
        $content = $content -replace 'Version-1\.2\.112-0E1A33', 'Version-1.2.113-0E1A33'
        $content = $content -replace '%D0%92%D0%B5%D1%80%D1%81%D0%B8%D1%8F-1\.2\.112-0E1A33', '%D0%92%D0%B5%D1%80%D1%81%D0%B8%D1%8F-1.2.113-0E1A33'
        $content = $content -replace 'S%C3%BCr%C3%BCm-1\.2\.112-0E1A33', 'S%C3%BCr%C3%BCm-1.2.113-0E1A33'
        $content = $content -replace '%E7%89%88%E6%9C%AC-1\.2\.112-0E1A33', '%E7%89%88%E6%9C%AC-1.2.113-0E1A33'
        $content = $content -replace '%E3%83%90%E3%83%BC%E3%82%B8%E3%83%A7%E3%83%B3-1\.2\.112-0E1A33', '%E3%83%90%E3%83%BC%E3%82%B8%E3%83%A7%E3%83%B3-1.2.113-0E1A33'
        $content = $content -replace 'verzi%C3%B3-1\.2\.112-0E1A33', 'verzi%C3%B3-1.2.113-0E1A33'
        $content = $content -replace 'alt="%D0%B2%D0%B5%D1%80%D1%81%D0%B8%D1%8F-1\.2\.112"', 'alt="%D0%B2%D0%B5%D1%80%D1%81%D0%B8%D1%8F-1.2.113"'
        $content = $content -replace 'alt="%E7%89%88%E6%9C%AC-1\.2\.112"', 'alt="%E7%89%88%E6%9C%AC-1.2.113"'
        $content = $content -replace 'alt="%E3%83%90%E3%83%BC%E3%82%B8%E3%83%A7%E3%83%B3-1\.2\.112"', 'alt="%E3%83%90%E3%83%BC%E3%82%B8%E3%83%A7%E3%83%B3-1.2.113"'
        Set-Content $path $content
        Write-Host "Updated $f"
    }
}