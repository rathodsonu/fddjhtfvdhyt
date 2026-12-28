import os
import re
import time
import threading
import subprocess
import webbrowser
from urllib.parse import quote_plus

import requests
import speech_recognition as sr
import pyttsx3
import pygame
from flask import Flask, render_template

# =================== CONFIGURATION ===================

# Set your OpenWeatherMap key as an environment variable named WEATHER_API_KEY.
WEATHER_API_KEY = os.getenv("WEATHER_API_KEY", "")

app = Flask(__name__)
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
SOUNDS_DIR = os.path.join(BASE_DIR, "sounds")
SONGS_DIR = os.path.join(BASE_DIR, "songs")

SYSTEM32_TASKKILL = os.path.join(
    os.environ.get("WINDIR", r"C:\Windows"), "System32", "taskkill.exe"
)

QUICK_LINKS = {
    "gmail": "https://mail.google.com",
    "google": "https://www.google.com",
    "facebook": "https://www.facebook.com",
    "instagram": "https://www.instagram.com",
    "github": "https://github.com",
}

APPS_PATHS = {
    "whatsapp": r"C:\Users\dnyan\AppData\Local\WhatsApp\WhatsApp.exe",
    "chrome": r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    "notepad": "notepad.exe",
    "calculator": "calc.exe",
    "paint": "mspaint.exe",
    "cmd": "cmd.exe",
}

MOBILE_APPS_WEB = {
    "whatsapp": "https://web.whatsapp.com",
    "instagram": "https://www.instagram.com",
    "facebook": "https://www.facebook.com",
    "gmail": "https://mail.google.com",
    "telegram": "https://web.telegram.org",
}

assistant_running = False
assistant_thread = None
assistant_lock = threading.Lock()

youtube_process = None
youtube_playing = False
local_song_process = None

# Initialize pygame audio without preventing the assistant from starting
# if an audio device is unavailable.
try:
    pygame.mixer.init()
    PYGAME_READY = True
except Exception as exc:
    print("Audio initialization warning:", exc)
    PYGAME_READY = False


# =================== SPEECH AND SOUND ===================

def play_tone(filename):
    if not PYGAME_READY:
        return

    path = os.path.join(SOUNDS_DIR, filename)
    if not os.path.isfile(path):
        return

    try:
        pygame.mixer.music.load(path)
        pygame.mixer.music.play()
        while pygame.mixer.music.get_busy():
            time.sleep(0.05)
    except Exception as exc:
        print("Sound error:", exc)


def speak(message):
    print("Assistant:", message)
    play_tone("google_start.mp3")

    try:
        engine = pyttsx3.init()
        engine.setProperty("rate", 150)
        voices = engine.getProperty("voices")
        if voices:
            engine.setProperty(
                "voice", voices[1].id if len(voices) > 1 else voices[0].id
            )
        engine.say(message)
        engine.runAndWait()
        engine.stop()
    except Exception as exc:
        print("Speech error:", exc)

    play_tone("google_end.mp3")


def listen():
    recognizer = sr.Recognizer()

    try:
        with sr.Microphone() as source:
            print("Calibrating for background noise...")
            recognizer.adjust_for_ambient_noise(source, duration=1)
            recognizer.energy_threshold = 400
            print("Listening...")
            audio = recognizer.listen(source, phrase_time_limit=6)

        query = recognizer.recognize_google(audio, language="en-IN")
        print("You said:", query)
        return query.lower().strip()

    except sr.UnknownValueError:
        speak("Sorry, I couldn't understand.")
    except sr.RequestError:
        speak("Internet connection issue.")
    except OSError as exc:
        print("Microphone error:", exc)
        speak("Microphone is not available.")
    except Exception as exc:
        print("Listening error:", exc)

    return ""


# =================== COMMAND NORMALIZATION ===================

def normalize(text):
    text = text.lower().strip()

    # Longer phrases first, so they are not partly replaced.
    replacements = {
        "chrome kholo": "open chrome",
        "chalu karo": "open",
        "band karo": "close",
        "search karo": "search",
        "kholo": "open",
        "khole": "open",
        "khol": "open",
        "chalu": "open",
        "dhoond": "search",
        "dhundo": "search",
        "naksha": "maps",
        "gaana": "song",
        "gana": "song",
        "music": "song",
        "band": "close",
        "chaloo": "open",
    }

    for old, new in replacements.items():
        text = re.sub(r"\b" + re.escape(old) + r"\b", new, text)

    return " ".join(text.split())


def ensure_url(value):
    value = value.strip()
    if value.startswith(("http://", "https://")):
        return value
    if "." in value and " " not in value:
        return "https://" + value
    return value


# =================== WEATHER ===================

def get_weather(city):
    if not WEATHER_API_KEY:
        speak("Weather API key is not configured.")
        print("Set the WEATHER_API_KEY environment variable.")
        return

    url = "https://api.openweathermap.org/data/2.5/weather"
    try:
        response = requests.get(
            url,
            params={
                "q": city,
                "appid": WEATHER_API_KEY,
                "units": "metric",
            },
            timeout=10,
        )
        data = response.json()

        if response.status_code == 200:
            temp = data["main"]["temp"]
            description = data["weather"][0]["description"]
            humidity = data["main"]["humidity"]
            speak(
                f"The weather in {city} is {temp} degree Celsius "
                f"with {description}. Humidity is {humidity} percent."
            )
        elif response.status_code == 404:
            speak("City not found.")
        else:
            print("Weather API response:", data)
            speak("Sorry, I could not get the weather right now.")

    except requests.RequestException as exc:
        print("Weather request error:", exc)
        speak("Unable to connect to the weather service.")
    except (KeyError, ValueError) as exc:
        print("Weather data error:", exc)
        speak("I could not read the weather information.")


# =================== WEBSITE AND APP HELPERS ===================

def open_website(url_or_query):
    value = url_or_query.strip()
    if not value:
        return False

    if value.lower() in QUICK_LINKS:
        webbrowser.open(QUICK_LINKS[value.lower()])
    elif "." in value and " " not in value:
        webbrowser.open(ensure_url(value))
    else:
        webbrowser.open(
            "https://www.google.com/search?q=" + quote_plus(value)
        )
    return True


def open_file_or_here(target):
    path = target.strip().strip('"').strip("'")

    if os.path.isabs(path) and os.path.exists(path):
        os.startfile(path)
        return True

    candidate = os.path.join(BASE_DIR, path)
    if os.path.exists(candidate):
        os.startfile(candidate)
        return True

    return False


def get_chrome_path():
    chrome = APPS_PATHS["chrome"]
    if os.path.isfile(chrome):
        return chrome
    return None


def open_app(app_name):
    app_name = app_name.lower().strip()
    if not app_name:
        speak("Please tell me the app name.")
        return

    # Website versions of common apps
    for name, url in MOBILE_APPS_WEB.items():
        if name in app_name:
            speak(f"Opening {name}")
            webbrowser.open(url)
            return

    if "youtube" in app_name:
        speak("Opening YouTube")
        webbrowser.open("https://www.youtube.com")
        return

    # Known desktop apps
    for name, path in APPS_PATHS.items():
        if name in app_name:
            try:
                if os.path.isabs(path) and not os.path.exists(path):
                    raise FileNotFoundError(path)
                if os.path.isabs(path):
                    os.startfile(path)
                else:
                    subprocess.Popen([path])
                speak(f"Opening {name}")
                return
            except Exception as exc:
                print("App launch error:", exc)
                speak(f"Could not open {name}.")
                return

    # Try a file or folder in the project directory
    try:
        if open_file_or_here(app_name):
            speak(f"Opening {app_name}")
            return
    except Exception as exc:
        print("File open error:", exc)

    # Last fallback: search the app name online
    speak(f"Searching for {app_name} on Google")
    open_website(app_name)


def close_app(app_name):
    app_name = app_name.lower().strip()
    if not app_name:
        speak("Please tell me which app to close.")
        return

    if "youtube" in app_name:
        app_name = "chrome"

    exe_name = None
    for name, path in APPS_PATHS.items():
        if name == app_name:
            exe_name = os.path.basename(path)
            break

    if exe_name is None and app_name.endswith(".exe"):
        exe_name = app_name

    if not exe_name:
        speak(f"I don't know how to close {app_name}.")
        return

    try:
        subprocess.run(
            [SYSTEM32_TASKKILL, "/F", "/IM", exe_name],
            check=False,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        speak(f"Close command sent for {app_name}.")
    except Exception as exc:
        print("Close app error:", exc)
        speak(f"Could not close {app_name}.")


# =================== MUSIC ===================

def play_song_on_youtube(song_name):
    global youtube_process, youtube_playing

    try:
        search_url = (
            "https://www.youtube.com/results?search_query="
            + quote_plus(song_name)
        )
        # Open the search page reliably; YouTube's HTML layout can change.
        webbrowser.open(search_url)
        youtube_playing = True
        youtube_process = None
        return True
    except Exception as exc:
        print("YouTube open error:", exc)
        return False


def play_song(song_name):
    global local_song_process

    song_path = os.path.join(SONGS_DIR, song_name + ".mp3")
    if not os.path.isfile(song_path):
        speak("Song not found in the songs folder.")
        return False

    try:
        # Windows opens the MP3 with the default music player.
        os.startfile(song_path)
        speak(f"Playing local song: {song_name}")
        return True
    except Exception as exc:
        print("Local song error:", exc)
        speak("Could not play the local song.")
        return False


def pause_song():
    speak("Pause and resume are not configured for the default music player.")


def resume_song():
    speak("Resume is not configured for the default music player.")


def stop_song():
    global youtube_process, youtube_playing

    if youtube_process and youtube_process.poll() is None:
        try:
            youtube_process.terminate()
        except Exception as exc:
            print("YouTube stop error:", exc)

    youtube_process = None
    youtube_playing = False
    speak("I sent the stop command where supported.")


# =================== COMMAND PROCESSOR ===================

def process_command(command):
    text = command.lower().strip()
    if not text:
        return True

    # Exit command
    if text in ("exit", "quit", "stop assistant", "close assistant"):
        speak("Bye bye, see you!")
        return False

    # Weather: supports "weather London" and "weather in London"
    if text.startswith("weather"):
        city = re.sub(r"^weather\b", "", text, count=1).strip()
        city = re.sub(r"^in\s+", "", city, count=1).strip()

        if city:
            get_weather(city)
        else:
            speak("Please tell me the city name.")
        return True

    # Play a song
    if text.startswith("play "):
        song_name = text[5:].strip()
        if song_name:
            local_path = os.path.join(SONGS_DIR, song_name + ".mp3")
            if os.path.isfile(local_path):
                play_song(song_name)
            else:
                speak(f"Searching YouTube for {song_name}")
                if not play_song_on_youtube(song_name):
                    speak("Could not open YouTube.")
        else:
            speak("Please tell me the song name.")
        return True

    if text in ("pause the song", "pause song", "pause"):
        pause_song()
        return True

    if text in ("resume the song", "resume song", "resume"):
        resume_song()
        return True

    if text in ("stop the song", "stop song", "stop music"):
        stop_song()
        return True

    # Close an app
    if text.startswith("close "):
        app_name = text[6:].strip()
        close_app(app_name)
        return True

    # Open an app, website, file or folder
    if text.startswith("open "):
        target = text[5:].strip()
        if target:
            open_app(target)
        else:
            speak("Please tell me what to open.")
        return True

    # Google search
    if text.startswith("search ") or text.startswith("google "):
        query = text.split(" ", 1)[1].strip()
        if query:
            speak(f"Searching for {query}")
            open_website(query)
        else:
            speak("What should I search?")
        return True

    # Google Maps
    if "map" in text:
        query = re.sub(r"\bmaps?\b", "", text).strip()
        if query:
            speak(f"Opening map for {query}")
            map_url = (
                "https://www.google.com/maps/search/" + quote_plus(query)
            )
            webbrowser.open(map_url)
        else:
            speak("Please tell me the location.")
        return True

    # Fallback search for unrecognized commands
    speak(f"Searching for {text}")
    open_website(text)
    return True


# =================== MAIN VOICE LOOP ===================

def main():
    global assistant_running

    assistant_running = True
    speak("Say hello ravan to start.")

    # Wait for the wake phrase
    while assistant_running:
        wake_word = listen()
        if "hello ravan" in wake_word:
            speak("Hi! How can I help you?")
            break
        time.sleep(0.3)

    if not assistant_running:
        return

    recognizer = sr.Recognizer()

    try:
        with sr.Microphone() as source:
            recognizer.adjust_for_ambient_noise(source, duration=1)

            while assistant_running:
                print("Listening for commands...")
                try:
                    audio = recognizer.listen(source, phrase_time_limit=7)
                    command = recognizer.recognize_google(
                        audio, language="en-IN"
                    )
                    print("You said:", command)

                    command = normalize(command)
                    if not process_command(command):
                        assistant_running = False
                        break

                except sr.UnknownValueError:
                    speak("Sorry, I didn't catch that.")
                except sr.RequestError:
                    speak("Internet problem.")
                except Exception as exc:
                    print("Command processing error:", exc)
                    speak("Something went wrong while processing that command.")

                time.sleep(0.4)

    except OSError as exc:
        print("Microphone error:", exc)
        speak("Microphone is not available.")
    finally:
        assistant_running = False


# =================== FLASK ROUTES ===================

@app.route("/")
def home():
    return render_template("index.html")


@app.route("/start-assistant")
def start_assistant():
    global assistant_thread

    with assistant_lock:
        if assistant_thread is not None and assistant_thread.is_alive():
            return "Assistant is already running."

        assistant_thread = threading.Thread(target=main, daemon=True)
        assistant_thread.start()

    return 'Voice assistant started! Say "hello ravan".'


@app.route("/stop-assistant")
def stop_assistant():
    global assistant_running
    assistant_running = False
    return "Assistant stop requested."


# =================== RUN FLASK ===================

if __name__ == "__main__":
    # Disable the reloader so Flask does not start duplicate assistant processes.
    app.run(host="0.0.0.0", port=5000, debug=False, use_reloader=False)
