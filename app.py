import asyncio
import json
import os
import re
import tempfile
from pathlib import Path

import edge_tts
import requests
import streamlit as st
from google import genai
from google.genai import types
from moviepy import (
    AudioFileClip,
    CompositeVideoClip,
    TextClip,
    VideoFileClip,
    concatenate_videoclips,
)

# Page configuration
st.set_page_config(
    page_title="ClickBank Shorts Video Maker",
    page_icon="🎬",
    layout="wide",
)

st.title("🎬 ClickBank Shorts & Reels Video Maker")
st.markdown(
    "Create 100% free vertical (9:16) Shorts/Reels videos with AI scripts, "
    "natural voiceovers, HD stock footage, and subtitles."
)

def get_secret(key: str) -> str:
    """Safely read a secret from st.secrets without failing if secrets.toml is absent."""
    try:
        return st.secrets.get(key, "")
    except Exception:
        return ""


default_gemini_key = get_secret("GEMINI_API_KEY")
default_pixabay_key = get_secret("PIXABAY_API_KEY")

# Sidebar Inputs
with st.sidebar:
    st.header("🔑 API Keys (100% Free)")
    gemini_api_key = st.text_input(
        "Free Gemini API Key",
        value=default_gemini_key,
        type="password",
        help="Get your free key from Google AI Studio (aistudio.google.com).",
    )
    pixabay_api_key = st.text_input(
        "Free Pixabay API Key",
        value=default_pixabay_key,
        type="password",
        help="Get your free key from Pixabay API (pixabay.com/api/docs/).",
    )

    st.divider()
    st.header("🎙️ Voice Settings")
    voice_options = {
        "Andrew (US Male - Natural)": "en-US-AndrewNeural",
        "Aria (US Female - Natural)": "en-US-AriaNeural",
        "Guy (US Male - Energetic)": "en-US-GuyNeural",
        "Sonia (UK Female - Natural)": "en-GB-SoniaNeural",
    }
    selected_voice_label = st.selectbox("Voiceover Voice", list(voice_options.keys()))
    selected_voice = voice_options[selected_voice_label]

# Main Inputs
col1, col2 = st.columns(2)
with col1:
    topic = st.text_input(
        "Target Topic / Product Name",
        placeholder="e.g., Java Burn Coffee Weight Loss Supplement",
    )
with col2:
    affiliate_link = st.text_input(
        "ClickBank Affiliate Link",
        placeholder="e.g., https://your-hop-link.clickbank.net",
    )


def clean_script_for_tts(text: str) -> str:
    """Remove any accidental stage directions or speaker labels."""
    text = re.sub(r"\[.*?\]", "", text)
    text = re.sub(r"\(.*?\)", "", text)
    text = re.sub(r"^\s*[A-Za-z]+:\s*", "", text, flags=re.MULTILINE)
    return re.sub(r"\s+", " ", text).strip()


def generate_content_with_gemini(api_key: str, product_topic: str, link: str) -> dict:
    """Use Gemini 3.5 Flash Lite to generate script, caption, and 3 stock keywords."""
    client = genai.Client(api_key=api_key)
    prompt = f"""
You are an expert short-form video marketer for YouTube Shorts, Instagram Reels, and TikTok.
Create content for this product/topic: "{product_topic}"
Affiliate link to include in the caption: "{link}"

Return a JSON object with exactly these 3 keys:
1. "script": A 45-second engaging viral hook script (around 100-115 words).
   - Start with a scroll-stopping hook in the first 3 seconds.
   - Focus on benefits, curiosity, and a strong call-to-action ("Check the link in the description/bio").
   - IMPORTANT: Write ONLY the exact spoken words. NO stage directions, NO brackets like [Music], NO parentheses like (pause), NO speaker labels.
2. "caption": A ready-to-post social media caption with a short hook, value, the affiliate link ({link}), and 5-7 relevant hashtags.
3. "keywords": A list of exactly 3 simple, single-word search keywords for stock videos (e.g. ["coffee", "fitness", "morning"]).
"""
    response = client.models.generate_content(
        model="gemini-3.5-flash-lite",
        contents=prompt,
        config=types.GenerateContentConfig(
            response_mime_type="application/json",
        ),
    )
    return json.loads(response.text)


async def _save_tts(text: str, voice: str, output_path: str) -> None:
    communicate = edge_tts.Communicate(text, voice)
    await communicate.save(output_path)


def generate_voiceover(text: str, voice: str, output_path: str) -> None:
    """Generate MP3 voiceover using edge-tts."""
    asyncio.run(_save_tts(text, voice, output_path))


def fetch_pixabay_videos(api_key: str, keywords: list[str], temp_dir: str) -> list[str]:
    """Fetch HD stock videos from Pixabay API for the given keywords."""
    video_paths = []
    seen_ids = set()

    for kw in keywords:
        url = "https://pixabay.com/api/videos/"
        params = {
            "key": api_key,
            "q": kw.strip(),
            "per_page": 5,
            "safesearch": "true",
        }
        resp = requests.get(url, params=params, timeout=20)
        resp.raise_for_status()
        data = resp.json()

        for hit in data.get("hits", []):
            vid_id = hit.get("id")
            if vid_id in seen_ids:
                continue
            videos = hit.get("videos", {})
            # Prefer medium or large HD MP4
            video_info = videos.get("medium") or videos.get("large") or videos.get("small")
            if not video_info or not video_info.get("url"):
                continue

            vid_url = video_info["url"]
            out_file = os.path.join(temp_dir, f"pixabay_{vid_id}.mp4")
            with requests.get(vid_url, stream=True, timeout=60) as r:
                r.raise_for_status()
                with open(out_file, "wb") as f:
                    for chunk in r.iter_content(chunk_size=8192):
                        f.write(chunk)

            seen_ids.add(vid_id)
            video_paths.append(out_file)
            break  # One good clip per keyword

    return video_paths


def resize_crop_vertical(clip: VideoFileClip, target_w: int = 1080, target_h: int = 1920) -> VideoFileClip:
    """Resize and center-crop a video clip to 9:16 vertical (1080x1920) using MoviePy v2."""
    scale = max(target_w / clip.w, target_h / clip.h)
    resized = clip.resized(scale)
    return resized.cropped(
        x_center=resized.w / 2,
        y_center=resized.h / 2,
        width=target_w,
        height=target_h,
    )


def build_subtitle_clips(script: str, total_duration: float) -> list[TextClip]:
    """Split script into short chunks and create timed MoviePy v2 TextClips."""
    words = script.split()
    if not words:
        return []

    chunk_size = 4
    chunks = [" ".join(words[i : i + chunk_size]) for i in range(0, len(words), chunk_size)]
    total_words = len(words)

    font_path = "C:/Windows/Fonts/arialbd.ttf"
    font_arg = font_path if os.path.exists(font_path) else None

    subtitle_clips = []
    current_time = 0.0

    for chunk in chunks:
        chunk_words = len(chunk.split())
        chunk_dur = (chunk_words / total_words) * total_duration
        if chunk_dur <= 0.1:
            continue

        txt_kwargs = {
            "text": chunk,
            "font_size": 64,
            "color": "white",
            "stroke_color": "black",
            "stroke_width": 4,
            "method": "caption",
            "size": (940, None),
            "text_align": "center",
        }
        if font_arg:
            txt_kwargs["font"] = font_arg

        txt_clip = (
            TextClip(**txt_kwargs)
            .with_start(current_time)
            .with_duration(chunk_dur)
            .with_position(("center", 1420))
        )
        subtitle_clips.append(txt_clip)
        current_time += chunk_dur

    return subtitle_clips


def create_final_video(
    video_paths: list[str],
    audio_path: str,
    script: str,
    output_path: str,
) -> None:
    """Combine vertical stock clips, voiceover, and subtitles into final_short.mp4."""
    audio_clip = AudioFileClip(audio_path)
    target_duration = audio_clip.duration

    raw_clips = []
    processed_clips = []
    try:
        for path in video_paths:
            c = VideoFileClip(path).without_audio()
            raw_clips.append(c)
            processed_clips.append(resize_crop_vertical(c))

        # Concatenate and loop if shorter than voiceover
        base_video = concatenate_videoclips(processed_clips, method="compose")
        if base_video.duration < target_duration:
            loops = int(target_duration // base_video.duration) + 1
            base_video = concatenate_videoclips([base_video] * loops, method="compose")

        base_video = base_video.subclipped(0, target_duration)
        subtitles = build_subtitle_clips(script, target_duration)

        final_clip = CompositeVideoClip([base_video, *subtitles]).with_audio(audio_clip)
        final_clip.write_videofile(
            output_path,
            fps=30,
            codec="libx264",
            audio_codec="aac",
            logger=None,
        )
    finally:
        audio_clip.close()
        for c in raw_clips:
            c.close()


if st.button("🚀 Generate Short Video", type="primary", use_container_width=True):
    if not gemini_api_key or not pixabay_api_key:
        st.error("Please enter both your Free Gemini API Key and Free Pixabay API Key in the sidebar.")
    elif not topic or not affiliate_link:
        st.error("Please enter both the Target Topic / Product Name and your ClickBank Affiliate Link.")
    else:
        output_video_path = os.path.abspath("final_short.mp4")

        with st.status("Creating your vertical Short...", expanded=True) as status:
            try:
                st.write("✍️ Writing viral 45-second script & caption with Gemini 3.5 Flash Lite...")
                ai_data = generate_content_with_gemini(gemini_api_key, topic, affiliate_link)
                clean_script = clean_script_for_tts(ai_data.get("script", ""))
                caption = ai_data.get("caption", "")
                keywords = ai_data.get("keywords", ["lifestyle", "success", "nature"])[:3]

                with tempfile.TemporaryDirectory() as tmp_dir:
                    audio_path = os.path.join(tmp_dir, "voiceover.mp3")
                    st.write("🎙️ Generating natural human voiceover with edge-tts...")
                    generate_voiceover(clean_script, selected_voice, audio_path)

                    st.write(f"🎥 Fetching HD stock videos from Pixabay for: {', '.join(keywords)}...")
                    video_paths = fetch_pixabay_videos(pixabay_api_key, keywords, tmp_dir)
                    if not video_paths:
                        raise RuntimeError("No stock videos found on Pixabay for the generated keywords.")

                    st.write("🎬 Rendering vertical 9:16 video with subtitles (MoviePy v2)...")
                    create_final_video(video_paths, audio_path, clean_script, output_video_path)

                status.update(label="✅ Your Short is ready!", state="complete", expanded=False)

                st.success("Video generated successfully!")
                res_col1, res_col2 = st.columns([1, 1])

                with res_col1:
                    st.subheader("📱 Preview (9:16)")
                    st.video(output_video_path)
                    with open(output_video_path, "rb") as f:
                        st.download_button(
                            label="⬇️ Download final_short.mp4",
                            data=f,
                            file_name="final_short.mp4",
                            mime="video/mp4",
                            type="primary",
                            use_container_width=True,
                        )

                with res_col2:
                    st.subheader("📝 Voiceover Script")
                    st.write(clean_script)
                    st.subheader("📣 Ready-to-Post Caption")
                    st.code(caption, language=None)
                    st.subheader("🔍 Stock Video Keywords")
                    st.write(", ".join(keywords))

            except Exception as exc:
                status.update(label="❌ Generation failed", state="error")
                st.error(f"An error occurred: {exc}")
