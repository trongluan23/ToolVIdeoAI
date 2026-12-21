"""Estimate burned-in caption typography from trusted OCR crops, locally.

Raster captions have no font metadata. Compare installed CJK faces; record
confidence and use an explicit fallback rather than claiming an exact font.
"""
from collections import Counter
from statistics import median
import math

from utils.subtitle_style import resolve_font
from utils.subtitle_style import DEFAULT_FONT
from utils.common import StudioError

FAMILIES = ('Microsoft YaHei', 'SimHei', 'SimSun', 'KaiTi')


def glyph_mask(text, path, size):
    from PIL import Image, ImageDraw, ImageFont
    import numpy as np
    font=ImageFont.truetype(str(path),size)
    box=font.getbbox(text)
    canvas=Image.new('L',(max(1,box[2]-box[0]),max(1,box[3]-box[1])),0)
    ImageDraw.Draw(canvas).text((-box[0],-box[1]),text,font=font,fill=255)
    return np.array(canvas),font


def score_crop(crop, template):
    import cv2
    import numpy as np
    gray=cv2.cvtColor(crop,cv2.COLOR_BGR2GRAY)
    # Most captions have bright fill and dark outline. Otsu also tolerates
    # anti-aliasing and yellow fill. Background-heavy crops are rejected.
    _,mask=cv2.threshold(gray,0,255,cv2.THRESH_BINARY+cv2.THRESH_OTSU)
    ink=cv2.findNonZero(mask)
    if ink is None: return None
    x,y,w,h=cv2.boundingRect(ink)
    mask=mask[y:y+h,x:x+w]
    ink=cv2.findNonZero((template>127).astype('uint8'))
    if ink is None:return None
    tx,ty,tw,th=cv2.boundingRect(ink)
    template=template[ty:ty+th,tx:tx+tw]
    ratio=(template.shape[1]/template.shape[0])/(w/h)
    if not .65<ratio<1.5 or not .08<np.mean(mask>0)<.78:return None
    actual=cv2.resize(mask,(320,48))>127
    expected=cv2.resize(template,(320,48))>127
    union=np.count_nonzero(actual|expected)
    return float(np.count_nonzero(actual&expected)/max(1,union))-.25*abs(math.log(ratio))


def estimate(video, samples, height, fallback, token):
    report={"method":"local-font-template-v1","exact_font":False,"samples":0,
            "reason":"Không đủ mẫu chữ rõ; dùng định dạng dự phòng đã chọn."}
    if len(samples)<3:return dict(fallback),report
    try:import cv2
    except ImportError:
        report['reason']='Thiếu bộ đọc ảnh local; dùng định dạng phụ đề dự phòng.'
        return dict(fallback),report
    candidates=[]
    for name in FAMILIES:
        try:candidates.append((name,resolve_font(name)[0]))
        except StudioError:pass
    capture=cv2.VideoCapture(str(video))
    votes=[]
    try:
        for sample in samples[:12]:
            token.check()
            if len(sample.get('text',''))<4:continue
            capture.set(cv2.CAP_PROP_POS_MSEC,sample['ms'])
            ok,frame=capture.read()
            if not ok:continue
            fh,fw=frame.shape[:2]
            x,y=round(sample['x']*fw),round(sample['y']*fh)
            w,h=round(sample['w']*fw),round(sample['h']*fh)
            if min(w,h)<8 or x<0 or y<0 or x+w>fw or y+h>fh:continue
            crop=frame[y:y+h,x:x+w]
            results=[]
            for name,path in candidates:
                template,font=glyph_mask(sample['text'],path,64)
                em=max(8,round(h*64/template.shape[0]))
                scored=[]
                for trial in range(max(8,em-2),em+3):
                    template,font=glyph_mask(sample['text'],path,trial)
                    score=score_crop(crop,template)
                    if score is not None:scored.append((score,trial))
                if scored:
                    score,em=max(scored)
                    # OCR glyph-box height -> font em size on the ASS 1080 canvas.
                    size=round(em*1080/fh)
                    results.append((score,name,size))
            if results:
                best=max(results)
                if best[0]>=.40:votes.append(best)
    finally:capture.release()
    if len(votes)<3:return dict(fallback),report
    family,count=Counter(v[1] for v in votes).most_common(1)[0]
    if count/len(votes)<.6:return dict(fallback),report
    selected=[v for v in votes if v[1]==family]
    size=round(median(v[2] for v in selected))
    if not 24<=size<=96:
        report['reason']='Cỡ chữ gốc ngoài khoảng hỗ trợ 24–96; dùng định dạng dự phòng.'
        return dict(fallback),report
    path,_=resolve_font(family)
    # Some Chinese fonts lack Vietnamese glyphs. Keep the visual family with
    # a local Vietnamese face rather than rendering replacement squares.
    _,font=glyph_mask('Tiếng Việt',path,64)
    missing=bytes(font.getmask('\uffff'))
    supported=all(bytes(font.getmask(c))!=missing for c in 'ếệỡựđ')
    output_family=family if supported else ('Times New Roman' if family in ('SimSun','KaiTi') else DEFAULT_FONT)
    resolve_font(output_family)
    report.update(samples=len(votes),matched_family=family,font_name=output_family,font_size=size,
                  confidence=round(median(v[0] for v in selected),3),
                  reason='Ước lượng phông/cỡ từ nhiều mẫu OCR; phông Việt cùng kiểu nếu phông Trung thiếu ký tự.')
    return {**fallback,'font_name':output_family,'font_size':size},report
