from pathlib import Path
import subprocess

import pytest

from core.source_subtitle_style import estimate, glyph_mask
from utils.common import CancellationToken
from utils.subtitle_style import resolve_font

FALLBACK={'font_name':'Arial','font_size':44,'font_color':'#FFD400'}


def test_no_evidence_keeps_explicit_fallback():
    style,report=estimate('missing.mp4',[],360,FALLBACK,CancellationToken())
    assert style==FALLBACK and report['exact_font'] is False and report['samples']==0


def test_missing_optional_image_reader_keeps_fallback(monkeypatch):
    import builtins
    original=builtins.__import__
    def load(name,*args,**kwargs):
        if name=='cv2':raise ImportError('fixture missing cv2')
        return original(name,*args,**kwargs)
    monkeypatch.setattr(builtins,'__import__',load)
    style,report=estimate('missing.mp4',[{}]*3,360,FALLBACK,CancellationToken())
    assert style==FALLBACK and report['samples']==0


@pytest.mark.parametrize('family',['Microsoft YaHei','SimSun'])
def test_font_shape_and_size_from_real_video(tmp_path,family):
    import numpy as np
    from PIL import Image
    text='我们今天一起回家'
    from utils.common import StudioError
    try:font=resolve_font(family)[0]
    except StudioError:pytest.skip(f'{family} chỉ có sẵn trên Windows')
    mask,_=glyph_mask(text,font,24)
    canvas=np.zeros((360,640,3),dtype=np.uint8)
    h,w=mask.shape;x=(640-w)//2;y=305
    canvas[y:y+h,x:x+w]=mask[:,:,None]
    png=tmp_path/'caption.png';Image.fromarray(canvas).save(png)
    video=tmp_path/'caption.mp4'
    subprocess.run(['ffmpeg','-v','error','-loop','1','-i',str(png),'-t','1','-pix_fmt','yuv420p',str(video)],check=True)
    samples=[{'ms':ms,'text':text,'x':x/640,'y':y/360,'w':w/640,'h':h/360} for ms in (100,400,700)]
    style,report=estimate(video,samples,360,FALLBACK,CancellationToken())
    assert report['matched_family']==family and report['samples']==3
    assert abs(style['font_size']-72)<=3
    assert style['font_color']=='#FFD400'
    assert report['exact_font'] is False


def test_background_only_does_not_invent_font(media):
    samples=[{'ms':ms,'text':'我们今天一起回家','x':.1,'y':.5,'w':.8,'h':.2} for ms in (100,400,700)]
    style,report=estimate(media,samples,90,FALLBACK,CancellationToken())
    assert style==FALLBACK and 'matched_family' not in report
