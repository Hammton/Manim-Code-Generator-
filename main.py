import os
import sys
sys.stdout.reconfigure(encoding='utf-8')  # Ensure UTF-8 for console output
import subprocess
import glob
import shutil
import re
import openai
from flask import Flask, request, render_template, jsonify
from gtts import gTTS
import uuid
import datetime

app = Flask(__name__)

# Set your OpenAI API key (ensure this environment variable is set)
openai.api_key = os.getenv("OPENAI_API_KEY")

# Ensure output directories exist
os.makedirs("static/videos", exist_ok=True)
os.makedirs("static/audio", exist_ok=True)
os.makedirs("static/thumbnails", exist_ok=True)

# Store history of generated animations
animation_history = []

def generate_audio(text, output_filename="static/audio/output.mp3"):
    """Generate audio narration using OpenAI TTS or gTTS."""
    if not text.strip():
        return None  # No audio if text is empty

    try:
        print("Generating audio with OpenAI TTS...")
        response = openai.Audio.create(
            model="tts-1",
            input=text,
            voice="alloy"
        )
        audio_data = response['data']
        with open(output_filename, 'wb') as f:
            f.write(audio_data)
        print(f"Audio saved using OpenAI TTS: {output_filename}")
        return output_filename
    except Exception as e:
        print(f"OpenAI TTS failed: {e}. Falling back to gTTS.")
        try:
            tts = gTTS(text)
            tts.save(output_filename)
            print(f"Audio generated using gTTS: {output_filename}")
            return output_filename
        except Exception as gtts_error:
            print(f"gTTS also failed: {gtts_error}")
            return None

def enhance_manim_code(code, audio_path=None):
    """Enhance the Manim code for better sequencing and aesthetics, including syncing audio."""
    # Clean up common API inconsistencies
    cleaned_code = code.replace("size=", "font_size=")
    cleaned_code = cleaned_code.replace("font_font_size=", "font_size=")
    cleaned_code = cleaned_code.replace("ShowCreation", "Create")
    cleaned_code = cleaned_code.replace("FadeOutAndShift", "FadeOut")
    
    # Enhance for chemical formulas
    if "\\mathrm" in cleaned_code:
        cleaned_code = cleaned_code.replace("Tex(r'\\mathrm", "MathTex(r'\\mathrm")
        cleaned_code = cleaned_code.replace('Tex(r"\\mathrm', 'MathTex(r"\\mathrm')

    # Add animation spacing after play commands if not already present
    if "self.wait" not in cleaned_code:
        cleaned_code = re.sub(r'(self\.play\([^)]+\))', r'\1\n        self.wait(0.5)', cleaned_code)

    # Add consistent background style if not present
    if "self.camera.background_color" not in cleaned_code:
        cleaned_code = re.sub(
            r'(class GeneratedScene\(Scene\):)',
            r'\1\n    def setup(self):\n        self.camera.background_color = "#1f1f1f"',
            cleaned_code
        )

    # Add default animation run time configuration if not present
    if "CONFIG" not in cleaned_code:
        cleaned_code = re.sub(
            r'(class GeneratedScene\(Scene\):)',
            r'\1\n    CONFIG = {\n        "default_animation_run_time": 1.5,\n    }',
            cleaned_code
        )

    # Add audio synchronization if audio is available
    if audio_path and 'self.add_sound(' not in cleaned_code:
        escaped_audio_path = audio_path.replace('\\', '\\\\')
        audio_delay = 1.0  # Adjust this delay (in seconds) as needed for synchronization
        cleaned_code = re.sub(
            r'(def construct\(self\):)',
            r'\1\n        self.wait(' + str(audio_delay) + r')\n        self.add_sound(r"' + escaped_audio_path + r'")',
            cleaned_code
        )

    # Add smooth transitions to all play commands
    cleaned_code = re.sub(
        r'self\.play\((.*?)\)',
        r'self.play(\1, run_time=1.2)',
        cleaned_code
    )

    return cleaned_code

@app.route('/', methods=['GET', 'POST'])
def index():
    generated_video = None
    error_message = ""
    generated_code_debug = ""
    audio_generated = False
    animation_info = {}

    if request.method == 'POST':
        # The user enters a topic or question.
        user_query = request.form.get('query', "").strip()
        if not user_query:
            error_message = "No animation query provided."
            return render_template("index.html", error=error_message, history=animation_history)

        # Generate unique ID for this animation
        animation_id = str(uuid.uuid4())[:8]
        output_video_path = os.path.join("static/videos", f"output_{animation_id}.mp4")
        output_audio_path = os.path.join("static/audio", f"output_{animation_id}.mp3")

        # --- Step 1: Generate detailed narration and code ---
        prompt = (
            "Generate a complete Manim (Community Edition 0.18.0) Python script with a scene class named 'GeneratedScene' "
            "that visually illustrates the topic: " + user_query + ".\n"
            "Your response must include two parts:\n"
            "1. The complete Python code wrapped in triple backticks (```python ... ```). "
            "Follow these CRITICAL guidelines for well-organized animations:\n"
            "   - Organize animations in clear logical sections with wait times between sections\n"
            "   - Use smooth transitions between elements (FadeIn, Transform)\n"
            "   - Use position_group.arrange() for organizing multiple objects\n"
            "   - Position elements using .to_edge(), .to_corner(), or .move_to()\n"
            "   - Add self.wait(1) between animation sequences\n"
            "   - Use color schemes appropriately (e.g., BLUE, GREEN, RED, etc.)\n"
            "   - Include a title at the beginning\n"
            "   - Use MobjectAnimation for smoother motion\n"
            "   - Do NOT use SVGMobject with external filenames\n"
            "   - For chemical formulas, use MathTex (e.g., MathTex(r\"CH_{4}\") for methane)\n"
            "2. A separate narration section that explains the animation step-by-step in a tutor-like manner. "
            "Wrap this narration section between <NARRATION> and </NARRATION> tags.\n"
            "The narration should match exactly what is shown in the animation with appropriate pauses."
        )

        try:
            code_response = openai.ChatCompletion.create(
                model="gpt-4",
                messages=[
                    {"role": "system", "content": "You are a Manim animation expert and an expert tutor. Your animations are well-organized, smooth, and professional."},
                    {"role": "user", "content": prompt}
                ],
                max_tokens=1200,
                temperature=0.7
            )
            full_response = code_response.choices[0].message['content'].strip()
        except Exception as e:
            error_message = f"Error generating code and narration: {str(e)}"
            return render_template("index.html", error=error_message, history=animation_history)

        # --- Step 2: Extract the generated code and narration ---
        code_match = re.search(r"```python\s*(.*?)```", full_response, re.DOTALL)
        if code_match:
            generated_code = code_match.group(1)
        else:
            generated_code = full_response  # fallback

        narration_match = re.search(r"<NARRATION>(.*?)</NARRATION>", full_response, re.DOTALL)
        if narration_match:
            narration_text = narration_match.group(1).strip()
        else:
            narration_text = ""

        print("Extracted Narration Text:")
        print(narration_text)

        # --- Step 3: Generate audio from the narration text ---
        audio_file = None
        if narration_text:
            audio_file = generate_audio(narration_text, output_audio_path)
            audio_generated = bool(audio_file)
        audio_path = os.path.abspath(output_audio_path) if audio_generated else None

        # --- Step 4: Enhance the generated code ---
        enhanced_code = enhance_manim_code(generated_code, audio_path)
        generated_code_debug = enhanced_code

        # --- Step 5: Save and run the Manim script ---
        script_path = f"generated_scene_{animation_id}.py"
        with open(script_path, "w", encoding="utf-8") as f:
            f.write(enhanced_code)

        try:
            cmd = ["python", "-m", "manim", "-qm", "-v", "WARNING", script_path, "GeneratedScene"]
            result = subprocess.run(cmd, capture_output=True, text=True, env=os.environ)
            if result.returncode != 0:
                error_message = f"Error running Manim: {result.stderr}"
                return render_template("index.html", error=error_message, code=generated_code_debug, history=animation_history)
        except Exception as e:
            error_message = f"Error running Manim: {str(e)}"
            return render_template("index.html", error=error_message, code=generated_code_debug, history=animation_history)

        # --- Step 6: Locate and serve the generated video ---
        video_pattern = os.path.join("media", "videos", f"generated_scene_{animation_id}", "**", "*.mp4")
        video_files = glob.glob(video_pattern, recursive=True)
        if not video_files:
            error_message = "Could not find the generated video file."
            return render_template("index.html", error=error_message, code=generated_code_debug, history=animation_history)
        
        video_file = max(video_files, key=os.path.getmtime)
        shutil.copy(video_file, output_video_path)
        generated_video = f"videos/output_{animation_id}.mp4"
        
        # Save to history
        animation_info = {
            "id": animation_id,
            "query": user_query,
            "video_path": generated_video,
            "audio_path": f"audio/output_{animation_id}.mp3" if audio_generated else None,
            "created_at": datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        }
        animation_history.insert(0, animation_info)  # Most recent first
        
        # Keep history limited to most recent 10 animations
        if len(animation_history) > 10:
            animation_history.pop()

    return render_template("index.html", video=generated_video, audio=audio_generated, 
                          audio_path=animation_info.get("audio_path", "audio/output.mp3"),
                          error=error_message, code=generated_code_debug, history=animation_history)

@app.route('/history', methods=['GET'])
def get_history():
    return jsonify(animation_history)

if __name__ == '__main__':
    app.run(debug=True, use_reloader=False)
