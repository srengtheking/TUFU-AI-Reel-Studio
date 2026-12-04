import asyncio, json, os, sqlite3, subprocess, uuid, textwrap
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from fastapi import FastAPI, Form, File, UploadFile, HTTPException
from fastapi.staticfiles import StaticFiles
import httpx

ROOT=Path(os.getenv('DATA_DIR','data')).resolve(); ROOT.mkdir(parents=True,exist_ok=True)
DB=ROOT/'jobs.db'; pool=ThreadPoolExecutor(max_workers=1)
app=FastAPI(title='TUFU AI Reel Studio')
def db(): return sqlite3.connect(DB,timeout=30)
with closing(db()) as c, c:
    c.execute('CREATE TABLE IF NOT EXISTS jobs (id TEXT PRIMARY KEY, status TEXT, progress INTEGER, message TEXT, outputs TEXT)')
    c.execute("UPDATE jobs SET status='failed',message='Interrupted by restart' WHERE status IN ('queued','running')")
def update(id,status,progress,message='',outputs=None):
    with closing(db()) as c,c: c.execute('INSERT OR REPLACE INTO jobs VALUES (?,?,?,?,?)',(id,status,progress,message,json.dumps(outputs or [])))
def run(*args):
    p=subprocess.run(['ffmpeg','-hide_banner','-loglevel','error','-y','-threads','2','-filter_threads','2','-filter_complex_threads','2',*map(str,args)],capture_output=True,text=True,timeout=1800)
    if p.returncode: raise RuntimeError(p.stderr[-1800:])
def duration(p):
    return float(subprocess.check_output(['ffprobe','-v','error','-show_entries','format=duration','-of','default=nw=1:nk=1',str(p)],text=True,timeout=30))
def script(topic,lang,seconds):
    r=httpx.post(os.getenv('OLLAMA_URL','http://localhost:11434')+'/api/generate',json={'model':os.getenv('OLLAMA_MODEL','qwen2.5:3b'),'prompt':f'Write only a spoken {"Khmer" if lang=="km" else "English"} short video narration for {seconds} seconds about: {topic}. No headings or markdown.','stream':False},timeout=240); r.raise_for_status(); return r.json()['response'].strip()
async def voice(text,lang,path):
    import edge_tts
    await edge_tts.Communicate(text,'km-KH-SreymomNeural' if lang=='km' else 'en-US-AriaNeural').save(str(path))
def timestamp(t):
    ms=round(t*1000); return f'{ms//3600000:02}:{ms//60000%60:02}:{ms//1000%60:02},{ms%1000:03}'
def captions(text,total,path):
    # Approximate timing; narration is not force-aligned.
    chunks=textwrap.wrap(text, width=32, break_long_words=True,break_on_hyphens=False) or ['']
    path.write_text('\n\n'.join(f'{i+1}\n{timestamp(i*total/len(chunks))} --> {timestamp((i+1)*total/len(chunks))}\n{s}' for i,s in enumerate(chunks)),encoding='utf-8')
SCALE='scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,setsar=1'
ENC=['-c:v','libx264','-preset','veryfast','-crf','23','-pix_fmt','yuv420p','-r','30']
def worker(id,mode,topic,lang,seconds,generate,narrate,images,video,music):
    d=ROOT/id
    try:
        update(id,'running',10,'Preparing content'); outputs=[]
        if mode=='long':
            total=duration(video)
            for i in range(min(20,int((total+seconds-0.001)//seconds))):
                name=f'reel-{i+1}.mp4'; run('-ss',i*seconds,'-i',video,'-t',seconds,'-map','0:v:0','-map','0:a?','-vf',SCALE,*ENC,'-c:a','aac','-movflags','+faststart',d/name); outputs.append(name); update(id,'running',min(95,20+5*i),'Rendering clips')
        else:
            text=script(topic,lang,seconds) if generate else topic
            (d/'script.txt').write_text(text,encoding='utf-8')
            audio=None
            if narrate and text.strip():
                update(id,'running',25,'Generating narration'); audio=d/'voice.mp3'; asyncio.run(voice(text,lang,audio)); seconds=max(seconds,duration(audio))
            if seconds>300: raise ValueError('Narration exceeds five minutes; shorten script')
            update(id,'running',40,'Rendering visuals'); parts=[]
            if images:
                for i,img in enumerate(images):
                    part=d/f'part{i}.mp4'; frames=max(1,round(seconds/len(images)*30)); run('-i',img,'-vf',SCALE+f",zoompan=z='min(zoom+0.0007,1.12)':x='iw/2-iw/zoom/2':y='ih/2-ih/zoom/2':d={frames}:s=1080x1920:fps=30",'-frames:v',frames,*ENC,part); parts.append(part)
            else:
                part=d/'part0.mp4'; run('-f','lavfi','-i','color=c=0x14283f:s=1080x1920:r=30','-t',seconds,*ENC,part); parts.append(part)
            manifest=d/'concat.txt'; manifest.write_text('\n'.join(f"file '{p.name}'" for p in parts)); base=d/'base.mp4'; run('-f','concat','-safe','0','-i',manifest,'-c','copy',base)
            args=['-i',base]; filters=[]
            if audio: args+=['-i',audio]
            if music: args+=['-stream_loop','-1','-i',music]
            if text.strip():
                sub=d/'captions.srt'; captions(text,seconds,sub); filters=['-vf',f"subtitles='{sub.as_posix()}':force_style='FontName=Noto Sans Khmer,FontSize=18,Alignment=2,MarginV=65,Outline=2'"]
            if audio and music: args+=['-filter_complex','[1:a]apad[v];[2:a]volume=0.12[m];[v][m]amix=inputs=2:duration=longest[a]','-map','0:v','-map','[a]']
            elif audio or music: args+=['-map','0:v','-map','1:a','-af','apad' if audio else 'volume=0.25']
            update(id,'running',80,'Adding captions and audio'); run(*args,*filters,'-t',seconds,*ENC,'-c:a','aac','-movflags','+faststart',d/'reel.mp4'); outputs=['reel.mp4']
        update(id,'done',100,'Ready',outputs)
    except Exception as e: update(id,'failed',100,str(e))
@app.get('/api/jobs/{id}')
def get_job(id:str):
    with closing(db()) as c: row=c.execute('SELECT * FROM jobs WHERE id=?',(id,)).fetchone()
    if not row: raise HTTPException(404,'Job not found')
    return dict(zip(['id','status','progress','message','outputs'],[*row[:4],[f'/media/{id}/{x}' for x in json.loads(row[4])]]))
@app.post('/api/jobs',status_code=202)
async def create(mode:str=Form(...),topic:str=Form(''),lang:str=Form('en'),seconds:int=Form(30),generate:bool=Form(False),narrate:bool=Form(True),images:list[UploadFile]=File(default=[]),video:UploadFile|None=File(None),music:UploadFile|None=File(None)):
    if mode not in ('text','image','long') or lang not in ('en','km') or not 5<=seconds<=120 or len(images)>20 or len(topic)>10000: raise HTTPException(400,'Invalid settings')
    if mode=='long' and not video or mode=='image' and not images or mode=='text' and not topic.strip(): raise HTTPException(400,'Missing required input')
    id=uuid.uuid4().hex; d=ROOT/id; d.mkdir()
    async def save(f,name):
        if not f: return None
        p=d/name; size=0
        with p.open('wb') as out:
            while chunk:=await f.read(1024*1024):
                size+=len(chunk)
                if size>500*1024*1024: raise HTTPException(413,'File exceeds 500 MB')
                out.write(chunk)
        return p
    imgs=[await save(f,f'image{i}') for i,f in enumerate(images)]; vid=await save(video,'input-video'); mus=await save(music,'input-music')
    update(id,'queued',0,'Waiting'); pool.submit(worker,id,mode,topic,lang,seconds,generate,narrate,imgs,vid,mus); return {'id':id}
@app.get('/api/health')
def health(): return {'status':'ok'}
app.mount('/media',StaticFiles(directory=ROOT),name='media')
app.mount('/',StaticFiles(directory=Path(__file__).resolve().parent.parent/'frontend',html=True),name='frontend')
