"""Inline the design system so local copies and embedded panels remain self-contained."""
from pathlib import Path
import re
TOPNAV=('<!--TOPNAV-BEGIN-->'
        '<nav id="siteNavBar" aria-label="サイト全体ナビ" hidden><div class="snav-inner">'
        '<a class="snav-brand" href="index.html#0">福島第一モニタリング</a>'
        '<div class="snav-links">'
        '<a href="index.html#0" data-nav="portal">トップ</a>'
        '<a href="Integrated-dashboard.html" data-nav="dashboard">ダッシュボード</a>'
        '<a href="water.html" data-nav="water">水質・水位</a>'
        '<a href="shore.html" data-nav="shore">港湾収支</a>'
        '<a href="Fukushima-Coast-3D.html" data-nav="coast">3Dマップ</a>'
        '<a href="index.html#7" data-nav="csv">調査・CSV</a>'
        '</div></div></nav>'
        '<script>(function(){try{'
        'var p=document.body.getAttribute(\'data-page\')||\'\';'
        'if(window.self!==window.top){document.body.classList.add(\'in-frame\');return;}'
        'if(location.protocol===\'file:\'&&/fukushima_integrated_dashboard/i.test(location.pathname))return;'
        'var b=document.getElementById(\'siteNavBar\');if(!b)return;b.hidden=false;'
        'var map={dashboard:\'dashboard\',water:\'water\',shore:\'shore\',viewer:\'coast\'};'
        'var act=map[p]||\'\';'
        'b.querySelectorAll(\'a[data-nav]\').forEach(function(a){if(a.getAttribute(\'data-nav\')===act)a.classList.add(\'active\');});'
        '}catch(e){}})();</script>'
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
