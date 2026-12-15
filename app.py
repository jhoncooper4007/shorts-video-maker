import streamlit as st
from google import genai
import edge_tts
import asyncio
import requests
import os
import textwrap
from PIL import Image, ImageDraw, ImageFont
import numpy as np
from moviepy import VideoFileClip, AudioFileClip, ImageClip, CompositeVideoClip, concatenate_videoclips

st.set_page_config(page_title="AI Shorts Video Maker", page_icon="🎬", layout="centered")

st.title("🎬 ClickBank AI Shorts & Reels Maker")
st.write("உங்கள் தலைப்பைக் கொடுங்கள்; AI தானாகவே ஸ்கிரிப்ட், குரல் மற்றும் வீடியோவை உருவாக்கித் தரும்.")

default_gemini = st.secrets.get("GEMINI_API_KEY", "") if hasattr(st, "secrets") else ""
default_pixabay = st.secrets.get("PIXABAY_API_KEY", "") if hasattr(st, "secrets") else ""

with st.sidebar:
    st.header("🔑 API Settings")
    gemini_key = st.text_input("Gemini API Key", value=default_gemini, type="password")
    pixabay_key = st.text_input("Pixabay API Key", value=default_pixabay, type="password")
    voice_choice = st.selectbox("Select Voice", ["en-US-ChristopherNeural (Male)", "en-US-JennyNeural (Female)"])

topic = st.text_input("🎯 Target Topic / Product Name", placeholder="e.g., 3 Morning Habits for Fast Weight Loss")
aff_link = st.text_input("🔗 ClickBank Affiliate Link", placeholder="https://clickbank.net...")

def create_subtitle_image(text, width=1080, height=1920):
    img = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    try:
        font = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", 58)
    except:
        font = ImageFont.load_default()
    
    wrapped_text = textwrap.fill(text, width=26)
    bbox = draw.multiline_textbbox((0, 0), wrapped_text, font=font)
    text_w = bbox[2] - bbox[0]
    text_h = bbox[3] - bbox[1]
    
    x = (width - text_w) // 2
    y = int(height * 0.72)
    
    padding = 25
    draw.rounded_rectangle([x - padding, y - padding, x + text_w + padding, y + text_h + padding], radius=20, fill=(0, 0, 0, 180))
    draw.multiline_text((x, y), wrapped_text, font=font, fill=(255, 255, 255, 255), align="center")
    return np.array(img)

async def generate_voice(text, voice, filename):
    communicate = edge_tts.Communicate(text, voice)
    await communicate.save(filename)

def generate_script_with_fallback(client, prompt):
    models_to_try = ["gemini-3.5-flash-lite", "gemini-3.5-flash", "gemini-3-flash-preview"]
    last_error = None
    for m in models_to_try:
        try:
            response = client.models.generate_content(model=m, contents=prompt)
            if response and response.text:
                return response.text
        except Exception as e:
            last_error = e
            continue
    raise last_error

if st.button("🚀 Generate Shorts Video", type="primary"):
    if not gemini_key or not pixabay_key:
        st.error("தயவுசெய்து இடது பக்கத்தில் Gemini மற்றும் Pixabay API Keys-ஐ உள்ளிடவும்.")
        st.stop()
    if not topic:
        st.error("தயவுசெய்து ஒரு தலைப்பை (Topic) உள்ளிடவும்.")
        st.stop()

    try:
        with st.spinner("1/4: வைரல் ஸ்கிரிப்ட் மற்றும் தலைப்பு உருவாகிறது..."):
            client = genai.Client(api_key=gemini_key.strip())
            prompt = f"""
            Write a 35-second engaging YouTube Shorts / Instagram Reels voiceover script about: '{topic}'.
            Rules:
            - Start with a strong 3-second hook.
            - Keep sentences short, punchy, and persuasive for affiliate marketing.
            - End with a Call to Action saying 'Check the link in bio or description to learn more'.
            - DO NOT include stage directions like [Music] or (smiling). Output ONLY the spoken words.
            
            Also provide a 1-word Pixabay video search keyword (use simple visual words like woman, health, wellness, nature, water) and a social media caption.
            Format strictly as:
            KEYWORD: <one simple visual word>
            SCRIPT: <spoken script>
            CAPTION: <engaging caption with hashtags>
            """
            raw_text = generate_script_with_fallback(client, prompt)
            
            keyword = "wellness"
            script = ""
            caption = ""
            
            for line in raw_text.splitlines():
                if line.startswith("KEYWORD:"):
                    keyword = line.replace("KEYWORD:", "").strip().split()[0]
                elif line.startswith("SCRIPT:"):
                    script = line.replace("SCRIPT:", "").strip()
                elif line.startswith("CAPTION:"):
                    caption = line.replace("CAPTION:", "").strip()
            
            if not script:
                script = raw_text

        with st.spinner("2/4: AI குரல் (Voiceover) உருவாகிறது..."):
            voice_id = voice_choice.split()[0]
            audio_file = "voice.mp3"
            loop = asyncio.new_event_loop()
            asyncio.set_event_loop(loop)
            loop.run_until_complete(generate_voice(script, voice_id, audio_file))
            
            audio_clip = AudioFileClip(audio_file)
            duration = audio_clip.duration

        with st.spinner(f"3/4: Pixabay-ல் இருந்து '{keyword}' வீடியோக்கள் டவுன்லோட் ஆகிறது..."):
            pix_url = "https://pixabay.com" + "/api/videos/"
            r = requests.get(pix_url, params={"key": pixabay_key.strip(), "q": keyword, "per_page": 5})
            if r.status_code != 200:
                st.error(f"Pixabay API Error ({r.status_code}): {r.text}")
                st.stop()
            res = r.json()
            hits = res.get("hits", [])
            if not hits:
                res = requests.get(pix_url, params={"key": pixabay_key.strip(), "q": "wellness", "per_page": 5}).json()
                hits = res.get("hits", [])
            
            video_clips = []
            current_dur = 0
            idx = 0
            
            while current_dur < duration and hits:
                hit = hits[idx % len(hits)]
                vid_url = hit["videos"]["medium"]["url"]
                vid_path = f"clip_{idx}.mp4"
                with open(vid_path, "wb") as f:
                    f.write(requests.get(vid_url).content)
                
                clip = VideoFileClip(vid_path).without_audio()
                clip = clip.resized(height=1920)
                if clip.w > 1080:
                    clip = clip.cropped(x_center=clip.w/2, width=1080)
                else:
                    clip = clip.resized(width=1080)
                
                video_clips.append(clip)
                current_dur += clip.duration
                idx += 1

            bg_video = concatenate_videoclips(video_clips, method="compose").subclipped(0, duration)

        with st.spinner("4/4: சப்டைட்டில்கள் சேர்த்து இறுதி வீடியோ தயாராகிறது..."):
            sentences = [s.strip() for s in script.replace("!", ".").replace("?", ".").split(".") if s.strip()]
            sec_per_sentence = duration / max(len(sentences), 1)
            
            sub_clips = []
            for i, sentence in enumerate(sentences):
                img_arr = create_subtitle_image(sentence)
                txt_clip = ImageClip(img_arr).with_start(i * sec_per_sentence).with_duration(sec_per_sentence)
                sub_clips.append(txt_clip)
            
            final_video = CompositeVideoClip([bg_video] + sub_clips).with_audio(audio_clip)
            output_file = "final_short.mp4"
            final_video.write_videofile(output_file, fps=24, codec="libx264", audio_codec="aac", logger=None)

        st.success("✅ உங்கள் Shorts வீடியோ வெற்றிகரமாகத் தயாராகிவிட்டது!")
        st.video(output_file)
        
        with open(output_file, "rb") as f:
            st.download_button("⬇️ Download MP4 Video", f, file_name="clickbank_short.mp4", mime="video/mp4")
        
        st.subheader("📝 Copy Caption for YouTube / Instagram / Facebook:")
        full_caption = f"{caption}\n\n🔗 Learn More Here: {aff_link}" if aff_link else caption
        st.text_area("Caption", value=full_caption, height=120)

    except Exception as e:
        st.error("வீடியோ உருவாக்கும்போது ஒரு பிழை ஏற்பட்டது:")
        st.exception(e)
