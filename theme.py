"""Inline the design system so local copies and embedded panels remain self-contained."""
from pathlib import Path
import re
TOPNAV=('<!--TOPNAV-BEGIN-->'
        '<div id="standaloneTopBar" hidden><a href="index.html#0">← 福島第一モニタリング トップへ戻る</a></div>'
        '<script>(function(){try{if(window.self===window.top&&!(location.protocol===\'file:\'&&/fukushima_integrated_dashboard/i.test(location.pathname))){var b=document.getElementById(\'standaloneTopBar\');if(b)b.hidden=false;}}catch(e){}})();</script>'
        '<!--TOPNAV-END-->')
def themed(page,name):
    css=Path(__file__).with_name('common.css').read_text(encoding='utf-8-sig')
    s=re.sub(r'<style id="commonUI">.*?</style>','',page,flags=re.S)
    s=re.sub(r'<!--TOPNAV-BEGIN-->.*?<!--TOPNAV-END-->','',s,flags=re.S)
    marker='<style id="commonUI">'+css+'</style>'
    pos=s.index('</style>')+8
    s=s[:pos]+marker+s[pos:]
    if 'noindex, nofollow' not in s[:1800]:
        s=s.replace('<title>','<meta name="robots" content="noindex, nofollow"><title>',1)
    if re.search(r'<body(?: |>)',s):
        s=re.sub(r'<body(?: data-page="\w+")?',f'<body data-page="{name}"',s,count=1)
    else:s=s.replace(marker,marker+f'<body data-page="{name}">',1)
    if name!='portal':
        s=re.sub(r'(<body\b[^>]*>)',lambda m:m.group(1)+TOPNAV,s,count=1)
    return s
