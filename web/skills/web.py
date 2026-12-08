import webbrowser
import os
import random
import subprocess

MUSIC_URLS = [
    "https://www.youtube.com/watch?v=LVbUNRwpXzw&list=PLiVejI-7fsMQjFvRDZ37LOcdxfy9i69oD",
    "https://www.youtube.com/watch?v=eUAd5f936Yg&list=RDeUAd5f936Yg&start_radio=1",
    "https://www.youtube.com/watch?v=jC-Xb4XNMlE&list=RDjC-Xb4XNMlE&start_radio=1",
    "https://www.youtube.com/watch?v=q-yhb-73YLQ&list=RDq-yhb-73YLQ&start_radio=1",
]
WEATHER_URL = "https://www.google.com/search?q=%D0%BF%D0%BE%D0%B3%D0%BE%D0%B4%D0%B0+%D1%87%D0%B5%D1%80%D0%BD%D0%BE%D0%B2%D1%86%D1%8B"
FILM_URL = "https://uaserials.my/105-druzi-1-10-sezon-1994-t2026.html"
MARKET_URLS = ["https://coinmarketcap.com/ru/", "https://cryptobubbles.net/en"]
NEWS_URL = "https://x.com/home"

from jarvis_audio import say_file

def act_music():
    webbrowser.open(random.choice(MUSIC_URLS))
    say_file("ack_gotovo", "Готово, сэр.")

def act_weather():
    webbrowser.open(WEATHER_URL)
    say_file("ack_gotovo", "Готово, сэр.")

def act_youtube():
    webbrowser.open("https://www.youtube.com")
    say_file("ack_gotovo", "Готово, сэр.")

def act_browser():
    webbrowser.open("https://www.google.com")
    say_file("ack_gotovo", "Готово, сэр.")

def act_film():
    webbrowser.open(FILM_URL)
    say_file("ack_gotovo", "Готово, сэр.")

def act_market():
    for url in MARKET_URLS:
        webbrowser.open_new_tab(url)
    say_file("ack_gotovo", "Готово, сэр.")

def act_news():
    webbrowser.open(NEWS_URL)
    say_file("ack_gotovo", "Готово, сэр.")