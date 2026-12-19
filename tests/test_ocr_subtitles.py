from dataclasses import asdict
from types import SimpleNamespace as NS
import pytest

pytest.importorskip("pypinyin", reason="Install the optional ocr dependencies for subtitle evidence tests")

from core.ocr_subtitles import consensus, reconcile, select_line, refine
from core.segments import Segment
from utils.common import CancellationToken, Cancelled


def row(id, start, end, text):
    return asdict(Segment(id, start, end, text))


def box(x,y,w,h):
    return [[x,y],[x+w,y],[x+w,y+h],[x,y+h]]


def test_horizontal_fragments_join_and_vertical_watermark_is_ignored():
    result=NS(boxes=[box(20,5,20,130),box(200,180,160,35),box(380,180,240,35)],
              txts=['水印字幕','获取天赋','【扮猪吃虎】'],scores=[.99,.99,.99])
    assert select_line(result,1000,300)['text']=='获取天赋【扮猪吃虎】'


def test_style_uses_one_line_height_even_for_two_line_caption():
    result=NS(boxes=[box(100,150,700,35),box(370,200,150,35)],
              txts=['去挑战一个炼气期三层的','小喽啰'],scores=[.99,.99])
    item=select_line(result,1000,300)
    assert item['style_line']['h']==pytest.approx(35/300)
    assert item['style_line']['text']=='小喽啰'


def test_consensus_requires_two_separated_agreeing_frames():
    item={'text':'获取天赋【扮猪吃虎】','score':.99}
    assert consensus([(0,item),(100,item),(200,None)])==item
    assert consensus([(0,item),(40,item),(200,None)]) is None
    assert consensus([(0,item),(100,{'text':'不一样的内容','score':.99}),(200,None)]) is None


def test_multiline_caption_preserves_upper_line_and_excludes_distant_screen_labels():
    result=NS(boxes=[box(100,25,600,25),box(100,150,700,35),box(370,200,150,35)],
              txts=['画面任务信息','去挑战一个炼气期三层的','小喽啰'],scores=[.99,.99,.99])
    assert select_line(result,1000,300)['text']=='去挑战一个炼气期三层的小喽啰'


def test_caption_repairs_homophones_and_joins_stt_fragments_without_duplicate_text():
    rows=[row('s1',0,1000,'本该评估清雲的他'),
          row('s2',1100,2000,'拿人资诚似下人'),row('s3',2000,3000,'拿孝子的表格')]
    evidence=[{'text':'本该平步青云的他','score':.99},
              {'text':'那人自称是齐元那小子的表哥','score':.99},
              {'text':'那人自称是齐元那小子的表哥','score':.99}]
    result,report=reconcile(rows,evidence)
    assert [r['id'] for r in result]==['s1','s2']
    assert result[1]['source_text']==evidence[1]['text']
    assert result[1]['start_ms']==1100 and result[1]['end_ms']==3000
    assert len(report['changes'])==2 and report['changes'][1]['ids']==['s2','s3']
    assert rows[0]['source_text']=='本该评估清雲的他'


def test_unrelated_screen_text_and_missing_subtitles_leave_speech_unchanged():
    rows=[row('s1',0,900,'你好朋友'),row('s2',1000,1900,'我们回家')]
    result,report=reconcile(rows,[{'text':'点赞关注分享','score':.999},None])
    assert result==rows and not report['changes'] and len(report['unresolved'])==1


def test_caption_cannot_drop_spoken_prefix_or_wrapped_trailing_phrase():
    rows=[row('s1',0,1000,'贱臂也看上你是你的福分'),
          row('s2',1100,3000,'如何让练气五层的黑虎帮帮主来追杀我这个金丹圆满啊')]
    evidence=[{'text':'爷看上你是你的福分','score':.999},
              {'text':'如何让炼气五层的黑虎帮帮主来追杀我这个','score':.999}]
    result,report=reconcile(rows,evidence)
    assert result[0]['source_text']=='贱臂爷看上你是你的福分'
    assert result[1]['source_text'].endswith('金丹圆满啊')
    assert report['changes'][0]['preserved_stt_prefix']=='贱臂'
    assert result[0]['warnings'] and result[1]['warnings']


def test_blank_and_low_confidence_ocr_are_not_evidence():
    assert select_line(NS(boxes=None,txts=None,scores=None),1000,300) is None
    assert select_line(NS(boxes=[box(100,180,200,35)],txts=['错误识别'],scores=[.6]),1000,300) is None
    assert select_line(NS(boxes=[box(0,180,300,35)],txts=['边缘被裁切的字幕'],scores=[.999]),1000,300) is None


def test_ocr_cannot_silently_remove_negation_or_internal_spoken_words():
    rows=[row('s1',0,1000,'我不能离开这里'),row('s2',1100,3000,'现在有人正在追杀我')]
    evidence=[{'text':'我能离开这里','score':.999},{'text':'现在正在追杀我','score':.999}]
    result,report=reconcile(rows,evidence)
    assert result==rows and len(report['unresolved'])==2 and not report['changes']


def test_short_neighbor_spoken_words_are_not_duplicated_by_full_caption():
    rows=[row('s1',0,300,'小子'),row('s2',300,1500,'你胆子挺肥嘛'),
          row('s3',2000,3000,'一个不讲先得的老六'),row('s4',3000,3400,'道子')]
    evidence=[None,{'text':'小子，你胆子挺肥嘛','score':.99},
              {'text':'一个不讲仙德的老六道子','score':.99},None]
    result,_=reconcile(rows,evidence)
    assert len(result)==2 and result[0]['id']=='s1' and result[1]['id']=='s3'
    assert result[0]['source_text']=='小子，你胆子挺肥嘛'
    assert result[1]['source_text'].count('道子')==1


def test_stable_subtitle_geometry_is_converted_to_source_coordinates():
    texts=['你好朋友','我们回家','明天再见']
    rows=[row(f's{i}',i*1000,i*1000+900,text) for i,text in enumerate(texts)]
    evidence=[{'text':text,'score':.99,'region':{'x':.1,'y':.6,'w':.8,'h':.3}} for text in texts]
    result,report=reconcile(rows,evidence)
    r=report['recommended_region']
    assert r['x']==.02 and r['w']==.96 and r['h']>=.18-1e-9
    assert r['y']<=.68+.6*.3 and r['y']+r['h']>=.68+.9*.3


def test_frame_checkpoints_resume_and_release_decoder(tmp_path,monkeypatch):
    cv2=pytest.importorskip('cv2');np=pytest.importorskip('numpy')
    video=tmp_path/'video 中文.mp4';video.write_bytes(b'fixture')
    reads=[];released=[];inferences=[]
    class Capture:
        def __init__(self,*a):pass
        def isOpened(self):return True
        def set(self,*a):pass
        def read(self):reads.append(1);return True,np.zeros((1000,1000,3),dtype=np.uint8)
        def release(self):released.append(1)
    monkeypatch.setattr(cv2,'VideoCapture',Capture)
    monkeypatch.setattr('workers.process.run_process',lambda args,*a,**k: __import__('pathlib').Path(args[-1]).write_bytes(b'proxy'))
    def engine(image,**kwargs):
        inferences.append(1)
        return NS(boxes=[box(200,200,300,35)],txts=['本该平步青云的他'],scores=[.999])
    rows=[row('s1',0,1000,'本该评估清雲的他')]
    result,_=refine(video,rows,tmp_path,CancellationToken(),engine=engine)
    # Completed OCR cleans up the large subtitle-strip.avi proxy while preserving frames-cache.json!
    assert not list((tmp_path / "ocr-frames").rglob("subtitle-strip.avi"))
    again,_=refine(video,rows,tmp_path,CancellationToken(),engine=engine)
    assert len(inferences)==2 and result==again and released==[1]
    assert result[0]['source_text']=='本该平步青云的他'
    token=CancellationToken();token.cancel()
    with pytest.raises(Cancelled):refine(video,rows,tmp_path,token,engine=engine)


def test_worker_ocr_runs_before_returning_transcript(tmp_path,monkeypatch):
    import wave
    fw=pytest.importorskip('faster_whisper')
    import core.ocr_subtitles as ocr
    from workers.speech import transcribe
    audio=tmp_path/'audio.wav'
    with wave.open(str(audio),'wb') as w:
        w.setnchannels(1);w.setsampwidth(2);w.setframerate(16000);w.writeframes(b'\0\0'*16000)
    class Model:
        def __init__(self,*a,**k):pass
        def transcribe(self,*a,**k):
            return iter([NS(words=[NS(start=.1,end=.9,word='半桌吃火')])]),NS(language='zh')
    monkeypatch.setattr(fw,'WhisperModel',Model)
    monkeypatch.setattr(ocr,'model_paths',lambda:{})
    def fix(video,rows,directory,token,progress):
        assert video=='source.mp4' and rows[0]['source_text']=='半桌吃火'
        return [{**rows[0],'source_text':'扮猪吃虎'}],{'matched_rows':1,'changes':[{}]}
    monkeypatch.setattr(ocr,'refine',fix)
    result=transcribe({'audio':str(audio),'video':'source.mp4','workspace':str(tmp_path),
                       'stt':{'model':'fixture','device':'cpu','ocr':True}})
    assert result['segments'][0]['source_text']=='扮猪吃虎' and result['ocr']['matched_rows']==1


def test_early_consensus_runs_mid_frame_only_when_endpoints_disagree(tmp_path, monkeypatch):
    cv2 = pytest.importorskip("cv2"); np = pytest.importorskip("numpy")
    video = tmp_path / "v.mp4"; video.write_bytes(b"fixture")
    class Capture:
        def __init__(self, *a): self.pos = 0
        def isOpened(self): return True
        def set(self, prop, val): self.pos = int(val)
        def read(self):
            img = np.zeros((100, 100, 3), dtype=np.uint8)
            img[0, 0, 0] = self.pos % 255
            return True, img
        def release(self): pass
    monkeypatch.setattr(cv2, "VideoCapture", Capture)
    monkeypatch.setattr("workers.process.run_process", lambda args, *a, **k: __import__("pathlib").Path(args[-1]).write_bytes(b"proxy"))

    seen_pos = []
    def engine(image, **kwargs):
        pos = int(image[0, 0, 0])
        seen_pos.append(pos)
        # .25 (pos=2) disagrees with .75 (pos=5), .50 (pos=3) agrees with .75!
        txt = "不一样的旧字幕" if pos == 2 else "本该平步青云的他"
        return NS(boxes=[box(20, 20, 40, 20)], txts=[txt], scores=[.99])

    res, _ = refine(video, [row("s1", 0, 1000, "本该评估清雲的他")], tmp_path, CancellationToken(), engine=engine)
    assert len(seen_pos) == 3  # endpoints disagreed -> midpoint tie-breaker ran!
    assert res[0]["source_text"] == "本该平步青云的他"


def test_direct_seek_samples_skip_full_video_proxy(tmp_path, monkeypatch):
    cv2 = pytest.importorskip("cv2"); np = pytest.importorskip("numpy")
    video = tmp_path / "v.mp4"; video.write_bytes(b"fixture")
    props = []
    class Capture:
        def __init__(self, path): self.path = str(path)
        def isOpened(self): return True
        def set(self, prop, val): props.append(prop)
        def read(self): return True, np.zeros((360, 640, 3), dtype=np.uint8)
        def release(self): pass
    monkeypatch.setattr(cv2, "VideoCapture", Capture)
    monkeypatch.setattr("workers.process.run_process", lambda *a, **k: pytest.fail("direct seek must not build the proxy strip"))
    def engine(image, **kw):
        h, w = image.shape[:2]
        return NS(boxes=[box(int(w * .2), int(h * .2), int(w * .4), int(h * .2))], txts=["本该平步青云的他"], scores=[.99])
    res, _ = refine(video, [row("s1", 0, 1000, "本该评估清雲的他")], tmp_path, CancellationToken(), engine=engine, direct_seek=True)
    assert res[0]["source_text"] == "本该平步青云的他"
    assert props and all(p == cv2.CAP_PROP_POS_MSEC for p in props)
    assert not list(tmp_path.glob("ocr-frames/*/subtitle-strip*.avi"))
