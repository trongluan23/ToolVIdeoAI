"""Validated ASS styling and installed-font lookup (Windows, macOS, Linux), independent of Qt."""
import os
import re
import sys
from functools import lru_cache
from pathlib import Path

from utils.common import StudioError

WINDOWS_UI_FONT = 'Segoe UI'
# Segoe UI ships only with Windows; elsewhere use a preinstalled face with full Vietnamese coverage.
DEFAULT_FONT = WINDOWS_UI_FONT if os.name == 'nt' else 'Arial' if sys.platform == 'darwin' else 'DejaVu Sans'


def portable_font(name):
    """Map the Windows default face to this platform's default so projects made on Windows still render."""
    return DEFAULT_FONT if name == WINDOWS_UI_FONT and os.name != 'nt' else name


def validate_style(value=None):
    if value is None: value={}
    if not isinstance(value,dict):
        raise StudioError('subtitle_style','Định dạng phụ đề cần là cấu hình hợp lệ.')
    size=value.get('font_size',44);name=value.get('font_name',DEFAULT_FONT);color=value.get('font_color','#FFFFFF')
    if (type(size) is not int or not 24<=size<=96 or not isinstance(name,str) or not name.strip()
            or len(name)>100 or any(c in name for c in ',{}\\/\r\n') or any(ord(c)<32 for c in name)
            or not isinstance(color,str) or not re.fullmatch(r'#[0-9a-fA-F]{6}',color)):
        raise StudioError('subtitle_style','Cỡ chữ cần 24–96, phông chữ hợp lệ và màu dạng #RRGGBB.')
    return {'font_size':size,'font_name':portable_font(name.strip()),'font_color':color.upper()}


@lru_cache(maxsize=64)
def resolve_font(name):
    """Use the installed bold face when present; measure the face ASS renders."""
    validate_style({'font_name':name})
    if os.name!='nt':
        return _resolve_unix_font(portable_font(name))
    system=Path(os.environ.get('WINDIR','C:/Windows'))/'Fonts'
    if name=='Segoe UI' and (system/'segoeuib.ttf').is_file():
        return system/'segoeuib.ttf',True
    candidates=[]
    if os.name=='nt':
        import winreg
        registry=r'SOFTWARE\Microsoft\Windows NT\CurrentVersion\Fonts'
        for hive in (winreg.HKEY_LOCAL_MACHINE,winreg.HKEY_CURRENT_USER):
            try:
                with winreg.OpenKey(hive,registry) as key:
                    for index in range(winreg.QueryInfoKey(key)[1]):
                        label,filename,_=winreg.EnumValue(key,index)
                        if not isinstance(filename,str):continue
                        label=re.sub(r'\s*\([^)]*\)\s*$','',label)
                        for family in label.split(' & '):
                            folded=family.casefold();wanted=name.casefold()
                            score=3 if folded==wanted+' bold' else 2 if folded==wanted+' semibold' else 1 if folded in (wanted,wanted+' regular') else 0
                            if not score:continue
                            path=Path(os.path.expandvars(filename))
                            if not path.is_absolute():
                                local=Path(os.environ.get('LOCALAPPDATA',''))/'Microsoft/Windows/Fonts'/path
                                path=local if hive==winreg.HKEY_CURRENT_USER and local.is_file() else system/path
                            if path.is_file():candidates.append((score,str(path)))
            except OSError:
                continue
    if not candidates:
        raise StudioError('subtitle_font',f'Không tìm được file phông {name} trên máy. Chọn phông đã cài như Segoe UI, Arial hoặc Tahoma.')
    score,path=max(candidates)
    return Path(path),score>=2


def _unix_font_dirs():
    home=Path.home()
    if sys.platform=='darwin':
        return [Path('/System/Library/Fonts'),Path('/System/Library/Fonts/Supplemental'),Path('/Library/Fonts'),home/'Library/Fonts']
    data=Path(os.environ.get('XDG_DATA_HOME') or home/'.local/share')
    return [Path('/usr/share/fonts'),Path('/usr/local/share/fonts'),data/'fonts',home/'.fonts']


@lru_cache(maxsize=1)
def _unix_font_index():
    """(family, style, path) of the first face in every installed font file; Pillow reads the names."""
    try:
        from PIL import ImageFont
    except ImportError:
        raise StudioError('subtitle_dependency','Tìm phông chữ cần Pillow. Cài extra desktop/render.') from None
    index=[]
    for folder in _unix_font_dirs():
        if not folder.is_dir():continue
        for path in sorted(folder.rglob('*')):
            if path.suffix.lower() not in ('.ttf','.otf','.ttc'):continue
            try:family,style=ImageFont.truetype(str(path),12).getname()
            except Exception:continue
            if family:index.append((family,style or '',str(path)))
    return tuple(index)


def _resolve_unix_font(name):
    wanted=name.casefold();candidates=[]
    for family,style,path in _unix_font_index():
        f=family.casefold();st=style.casefold()
        full=f'{f} {st}'.strip()
        if full==wanted+' bold' or (f==wanted and st=='bold'):score=3
        elif full==wanted+' semibold' or (f==wanted and st in ('semibold','demibold')):score=2
        elif f==wanted and st in ('','regular','normal','book','roman'):score=1
        else:continue
        candidates.append((score,path))
    if not candidates:
        raise StudioError('subtitle_font',f'Không tìm được file phông {name} trên máy. Chọn phông đã cài như {DEFAULT_FONT}, Arial hoặc Times New Roman.')
    score,path=max(candidates)
    return Path(path),score>=2
