import re

files = ["README.md", "README.tr.md", "README.es.md", "README.pt.md", "README.de.md", 
         "README.fr.md", "README.hu.md", "README.pl.md", "README.ru.md", "README.ar.md", 
         "README.zh.md", "README.ja.md"]

for f in files:
    path = f"C:\\Users\\HP\\ClipForge\\{f}"
    try:
        with open(path, 'r', encoding='utf-8') as fp:
            content = fp.read()
        
        # Replace version numbers
        content = content.replace('version-1.2.112-0E1A33', 'version-1.2.113-0E1A33')
        content = content.replace('version-1.2.112', 'version-1.2.113')
        content = content.replace('v1.2.112/', 'v1.2.113/')
        content = content.replace('SharkyClips-Setup-1.2.112.exe', 'SharkyClips-Setup-1.2.113.exe')
        
        # Replace alt text versions (various languages)
        content = content.replace('alt="Version 1.2.112"', 'alt="Version 1.2.113"')
        content = content.replace('alt="Версия 1.2.112"', 'alt="Версия 1.2.113"')
        content = content.replace('alt="Versão 1.2.112"', 'alt="Versão 1.2.113"')
        content = content.replace('alt="Versie 1.2.112"', 'alt="Versie 1.2.113"')
        content = content.replace('alt="Sürüm 1.2.112"', 'alt="Sürüm 1.2.113"')
        content = content.replace('alt="バージョン 1.2.112"', 'alt="バージョン 1.2.113"')
        content = content.replace('alt="버전 1.2.112"', 'alt="버전 1.2.113"')
        content = content.replace('alt="版本 1.2.112"', 'alt="版本 1.2.113"')
        content = content.replace('alt="1.2.112-es verzió"', 'alt="1.2.113-es verzió"')
        content = content.replace('alt="1.2.112"', 'alt="1.2.113"')
        
        # URL encoded versions
        content = content.replace('Wersja-1.2.112-0E1A33', 'Wersja-1.2.113-0E1A33')
        content = content.replace('Versi%C3%B3n-1.2.112-0E1A33', 'Versi%C3%B3n-1.2.113-0E1A33')
        content = content.replace('Vers%C3%A3o-1.2.112-0E1A33', 'Vers%C3%A3o-1.2.113-0E1A33')
        content = content.replace('Version-1.2.112-0E1A33', 'Version-1.2.113-0E1A33')
        content = content.replace('%D0%92%D0%B5%D1%80%D1%81%D0%B8%D1%8F-1.2.112-0E1A33', '%D0%92%D0%B5%D1%80%D1%81%D0%B8%D1%8F-1.2.113-0E1A33')
        content = content.replace('S%C3%BCr%C3%BCm-1.2.112-0E1A33', 'S%C3%BCr%C3%BCm-1.2.113-0E1A33')
        content = content.replace('%E7%89%88%E6%9C%AC-1.2.112-0E1A33', '%E7%89%88%E6%9C%AC-1.2.113-0E1A33')
        content = content.replace('%E3%83%90%E3%83%BC%E3%82%B8%E3%83%A7%E3%83%B3-1.2.112-0E1A33', '%E3%83%90%E3%83%BC%E3%82%B8%E3%83%A7%E3%83%B3-1.2.113-0E1A33')
        content = content.replace('verzi%C3%B3-1.2.112-0E1A33', 'verzi%C3%B3-1.2.113-0E1A33')
        
        with open(path, 'w', encoding='utf-8') as fp:
            fp.write(content)
        print(f"Updated {f}")
    except Exception as e:
        print(f"Error updating {f}: {e}")