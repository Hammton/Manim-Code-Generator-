import os
import sys
sys.stdout.reconfigure(encoding='utf-8')  # Ensure UTF-8 for console output
import subprocess
import glob
import shutil
import re
import openai
from flask import Flask, request, render_template
from gtts import gTTS

app = Flask(__name__)

# Set your OpenAI API key (ensure this environment variable is set)
openai.api_key = os.getenv("OPENAI_API_KEY")

# Ensure output directories exist
os.makedirs("static/videos", exist_ok=True)
os.makedirs("static/audio", exist_ok=True)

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

@app.route('/', methods=['GET', 'POST'])
def index():
    generated_video = None
    error_message = ""
    generated_code_debug = ""
    audio_generated = False

    if request.method == 'POST':
        # The user enters a topic or question.
        user_query = request.form.get('query', "").strip()
        if not user_query:
            error_message = "No animation query provided."
            return render_template("index.html", error=error_message)

        # --- Step 1: Generate detailed narration and code ---
        # Instruct the model to use MathTex for chemical formulas.
        prompt = (
            "Generate a complete Manim (Community Edition 0.18.0) Python script with a scene class named 'GeneratedScene' "
            "that visually illustrates the topic: " + user_query + ".\n"
            "Your response must include two parts:\n"
            "1. The complete Python code wrapped in triple backticks (```python ... ```). "
            "Do NOT use SVGMobject with external filenames. Instead, use built-in shapes (e.g., Circle, Ellipse, or Square) "
            "to represent objects such as a leaf or water droplet. For any chemical formulas, use MathTex. "
            "For example, for methane use: MathTex(r\"CH_{4}\"), for oxygen use: MathTex(r\"2O_{2}\"), "
            "for carbon dioxide use: MathTex(r\"CO_{2}\"), and for water use: MathTex(r\"2H_{2}O\").\n"
            "2. A separate narration section that exactly describes what is displayed in the animation, explaining each element step-by-step "
            "in a tutor-like manner. Wrap this narration section between <NARRATION> and </NARRATION> tags.\n"
            "The narration should match exactly what the animation displays."
        )

        try:
            code_response = openai.ChatCompletion.create(
                model="gpt-4",
                messages=[
                    {"role": "system", "content": "You are a Manim expert and an expert tutor."},
                    {"role": "user", "content": prompt}
                ],
                max_tokens=800,
                temperature=0.7
            )
            full_response = code_response.choices[0].message['content'].strip()
        except Exception as e:
            error_message = f"Error generating code and narration: {str(e)}"
            return render_template("index.html", error=error_message)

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
            audio_file = generate_audio(narration_text)
            audio_generated = bool(audio_file)
        audio_path = os.path.abspath("static/audio/output.mp3") if audio_generated else None

        # --- Step 4: Clean up the generated code ---
        # Replace common issues to align with Manim's API and ensure MathTex for chemical formulas.
        cleaned_code = generated_code.replace("size=", "font_size=")
        cleaned_code = cleaned_code.replace("font_font_size=", "font_size=")
        cleaned_code = cleaned_code.replace("ShowCreation", "Create")
        cleaned_code = cleaned_code.replace("FadeOutAndShift", "FadeOut")
        
        # If the code uses Tex with \mathrm, change it to MathTex for chemical formulas.
        if "\\mathrm" in cleaned_code:
            cleaned_code = cleaned_code.replace("Tex(r'\\mathrm", "MathTex(r'\\mathrm")
            cleaned_code = cleaned_code.replace('Tex(r"\\mathrm', 'MathTex(r"\\mathrm')

        # Ensure the code includes self.add_sound with the audio file.
        if audio_generated and 'self.add_sound(' not in cleaned_code:
            escaped_audio_path = audio_path.replace('\\', '\\\\')
            cleaned_code = re.sub(
                r'(def construct\(self\):)',
                r'\1\n        self.add_sound(r"' + escaped_audio_path + '")',
                cleaned_code
            )

        # --- Step 5: Save and run the Manim script ---
        script_path = "generated_scene.py"
        with open(script_path, "w", encoding="utf-8") as f:
            f.write(cleaned_code)
        generated_code_debug = cleaned_code

        try:
            cmd = ["python", "-m", "manim", "-qm", "-v", "WARNING", script_path, "GeneratedScene"]
            result = subprocess.run(cmd, capture_output=True, text=True, env=os.environ)
            if result.returncode != 0:
                error_message = f"Error running Manim: {result.stderr}"
                return render_template("index.html", error=error_message, code=generated_code_debug)
        except Exception as e:
            error_message = f"Error running Manim: {str(e)}"
            return render_template("index.html", error=error_message, code=generated_code_debug)

        # --- Step 6: Locate and serve the generated video ---
        video_pattern = os.path.join("media", "videos", "generated_scene", "**", "*.mp4")
        video_files = glob.glob(video_pattern, recursive=True)
        if not video_files:
            error_message = "Could not find the generated video file."
            return render_template("index.html", error=error_message, code=generated_code_debug)
        video_file = max(video_files, key=os.path.getmtime)
        output_video_path = os.path.join("static/videos", "output.mp4")
        shutil.copy(video_file, output_video_path)
        generated_video = "videos/output.mp4"

    return render_template("index.html", video=generated_video, audio=audio_generated, error=error_message, code=generated_code_debug)

if __name__ == '__main__':
    app.run(debug=True, use_reloader=False)
