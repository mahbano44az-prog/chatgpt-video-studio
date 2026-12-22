import os, uuid, subprocess, textwrap, math
from pathlib import Path
from typing import Literal
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from PIL import Image, ImageDraw, ImageFont

DATA = Path(os.getenv("VIDEO_DATA_DIR", "/data"))
OUT = DATA / "renders"
OUT.mkdir(parents=True, exist_ok=True)
FONT_PATHS = [
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
]
app = FastAPI(title="ChatGPT Video Studio", version="1.0.0",
              description="Free storyboard-based MP4 renderer for a custom GPT Action.")
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])

class VideoRequest(BaseModel):
    topic: str = Field(..., min_length=3, max_length=1200)
    minutes: int = Field(1, ge=1, le=10)
    scenes: int = Field(8, ge=3, le=30)
    style: str = Field("سینمایی اکشن", max_length=100)
    language: Literal["فارسی", "English"] = "فارسی"
    quality: Literal["720p", "1080p"] = "720p"

def get_font(size):
    for p in FONT_PATHS:
        if Path(p).exists():
            try: return ImageFont.truetype(p, size)
            except Exception: pass
    return ImageFont.load_default()

def make_story(req):
    topic = req.topic.strip()
    scenes = []
    beats_fa = [
        ("قلاب آغازین", "با یک تصویر قدرتمند و سؤال‌برانگیز شروع کن."),
        ("معرفی جهان", "محیط، قهرمان و خطر اصلی را معرفی کن."),
        ("آغاز بحران", "تهدید اصلی آشکار می‌شود و تنش بالا می‌رود."),
        ("نخستین رویارویی", "قهرمان برای نخستین بار با مانع روبه‌رو می‌شود."),
        ("نقطه عطف", "یک اتفاق غیرمنتظره مسیر داستان را تغییر می‌دهد."),
        ("اوج درگیری", "تنش و مقیاس ماجرا به بالاترین سطح می‌رسد."),
        ("نتیجه رویارویی", "پیامد تصمیم قهرمان نشان داده می‌شود."),
        ("پایان و دعوت", "پایانی به‌یادماندنی و زمینه‌ای برای ادامه ارائه کن.")
    ]
    beats_en = [
        ("Opening hook", "Start with a striking image and a compelling question."),
        ("World introduction", "Introduce the setting, hero, and central threat."),
        ("Crisis begins", "Reveal the danger and raise the tension."),
        ("First confrontation", "The hero faces the first major obstacle."),
        ("Turning point", "An unexpected event changes the direction."),
        ("Climax", "Bring the conflict to its highest intensity."),
        ("Resolution", "Show the consequences of the hero's choice."),
        ("Ending", "Deliver a memorable ending and a continuation hook.")
    ]
    beats = beats_fa if req.language == "فارسی" else beats_en
    duration = max(1, (req.minutes * 60) // req.scenes)
    for i in range(req.scenes):
        name, beat = beats[i % len(beats)]
        if req.language == "فارسی":
            prompt = f"{beat} موضوع: {topic}. سبک بصری: {req.style}. قاب عریض سینمایی، ترکیب‌بندی واضح، نورپردازی دراماتیک."
            narration = f"در این بخش از داستان «{topic}»، {beat}"
        else:
            prompt = f"{beat} Topic: {topic}. Visual style: {req.style}. Cinematic widescreen composition, clear focal point, dramatic lighting."
            narration = f"In this part of the story '{topic}', {beat}"
        scenes.append({"index": i+1, "title": name, "visual_prompt": prompt,
                       "narration_text": narration, "duration_seconds": duration})
    # distribute remainder to first scenes to match requested runtime exactly
    remainder = req.minutes * 60 - duration * req.scenes
    for i in range(remainder):
        scenes[i]["duration_seconds"] += 1
    return {"title": topic[:90], "description": f"{req.minutes}-minute {req.style} storyboard video",
            "total_duration_seconds": req.minutes*60, "style": req.style, "scenes": scenes,
            "limitation": "MP4 is an animated text storyboard with camera-style motion, not AI-generated live-action footage."}

def wrap_text(draw, text, font, max_width):
    words = text.split()
    lines, line = [], ""
    for word in words:
        trial = (line + " " + word).strip()
        if draw.textbbox((0,0), trial, font=font)[2] <= max_width:
            line = trial
        else:
            if line: lines.append(line)
            line = word
    if line: lines.append(line)
    return lines

def render_card(scene, idx, total, path, width, height):
    im = Image.new("RGB", (width, height), (7, 13, 30))
    d = ImageDraw.Draw(im)
    # abstract cinematic background
    for y in range(height):
        c = int(15 + 25*y/height)
        d.line((0,y,width,y), fill=(5, c, min(70, c+30)))
    d.ellipse((int(width*.67), -int(height*.2), int(width*1.1), int(height*.55)),
              outline=(40, 125, 170), width=max(3,width//300))
    d.rectangle((0,int(height*.80),width,height), fill=(3,7,17))
    title_font = get_font(max(28, width//25))
    body_font = get_font(max(18, width//48))
    small_font = get_font(max(16, width//65))
    title = scene["title"]
    d.text((int(width*.07),int(height*.22)), title, font=title_font, fill=(245,248,255))
    body = scene["visual_prompt"]
    lines = wrap_text(d, body, body_font, int(width*.82))[:5]
    y = int(height*.39)
    for line in lines:
        d.text((int(width*.07),y), line, font=body_font, fill=(160,205,225))
        y += int(height*.055)
    d.text((int(width*.07),int(height*.86)), f"SCENE {idx:02d}/{total:02d}", font=small_font, fill=(70,190,220))
    d.text((int(width*.07),int(height*.92)), "CHATGPT VIDEO STUDIO", font=small_font, fill=(120,140,165))
    im.save(path, quality=92)

def render_video(story, quality):
    if not shutil_which("ffmpeg"):
        raise RuntimeError("FFmpeg is missing on the host.")
    width, height = (1280,720) if quality == "720p" else (1920,1080)
    job = uuid.uuid4().hex[:12]
    work = OUT / f"work_{job}"
    work.mkdir(parents=True, exist_ok=True)
    clips = []
    for i, scene in enumerate(story["scenes"]):
        still = work / f"scene_{i:03d}.jpg"
        clip = work / f"clip_{i:03d}.mp4"
        render_card(scene, i+1, len(story["scenes"]), still, width, height)
        dur = scene["duration_seconds"]
        vf = f"scale={width}:{height},zoompan=z='min(zoom+0.00015,1.05)':d=1:s={width}x{height}:fps=24,format=yuv420p"
        subprocess.run(["ffmpeg","-y","-loop","1","-i",str(still),"-t",str(dur),
                        "-vf",vf,"-r","24","-c:v","libx264","-preset","ultrafast",
                        "-pix_fmt","yuv420p",str(clip)], check=True, capture_output=True)
        clips.append(clip)
    concat = work / "concat.txt"
    concat.write_text("".join(f"file '{p.as_posix()}'\n" for p in clips), encoding="utf-8")
    final = OUT / f"{job}.mp4"
    subprocess.run(["ffmpeg","-y","-f","concat","-safe","0","-i",str(concat),
                    "-c","copy","-movflags","+faststart",str(final)], check=True, capture_output=True)
    return final

def shutil_which(name):
    import shutil
    return shutil.which(name)

@app.get("/health")
def health():
    return {"status":"ok","service":"ChatGPT Video Studio","paid_ai_api_required":False}

@app.post("/storyboard")
def storyboard(req: VideoRequest):
    return make_story(req)

@app.post("/videos")
def create_video(req: VideoRequest):
    story = make_story(req)
    try:
        final = render_video(story, req.quality)
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e)[:500])
    base = os.getenv("PUBLIC_BASE_URL","").rstrip("/")
    if not base:
        raise HTTPException(status_code=500, detail="Set PUBLIC_BASE_URL to the deployed HTTPS service URL.")
    return {"status":"completed","title":story["title"],"format":"mp4",
            "resolution":req.quality,"duration_seconds":story["total_duration_seconds"],
            "download_url":f"{base}/videos/{final.name}",
            "note":story["limitation"]}

@app.get("/videos/{filename}")
def get_video(filename: str):
    if not filename.endswith(".mp4") or "/" in filename or "\\" in filename:
        raise HTTPException(status_code=400, detail="Invalid filename")
    path = (OUT / filename).resolve()
    if path.parent != OUT.resolve() or not path.is_file():
        raise HTTPException(status_code=404, detail="Video not found")
    return FileResponse(path, media_type="video/mp4", filename=filename)
