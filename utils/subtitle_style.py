"""Validated ASS styling and Windows font lookup, independent of Qt."""
import os
import re
from functools import lru_cache
from pathlib import Path

from utils.common import StudioError


def validate_style(value=None):
    if value is None: value={}
    if not isinstance(value,dict):
        raise StudioError('subtitle_style','Định dạng phụ đề cần là cấu hình hợp lệ.')
    size=value.get('font_size',44);name=value.get('font_name','Segoe UI');color=value.get('font_color','#FFFFFF')
    if (type(size) is not int or not 24<=size<=96 or not isinstance(name,str) or not name.strip()
            or len(name)>100 or any(c in name for c in ',{}\\/\r\n') or any(ord(c)<32 for c in name)
            or not isinstance(color,str) or not re.fullmatch(r'#[0-9a-fA-F]{6}',color)):
        raise StudioError('subtitle_style','Cỡ chữ cần 24–96, phông chữ hợp lệ và màu dạng #RRGGBB.')
    return {'font_size':size,'font_name':name.strip(),'font_color':color.upper()}


@lru_cache(maxsize=64)
def resolve_font(name):
    """Use the installed bold face when present; measure the face ASS renders."""
    validate_style({'font_name':name})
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
