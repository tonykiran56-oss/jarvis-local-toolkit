import os
from datetime import datetime
from jarvis_audio import say_file

# Окна приёма пищи
MEALS = {
    "breakfast": ((8, 0), (9, 0)),
    "lunch": ((13, 0), (14, 0)),
    "dinner": ((20, 0), (21, 0)),
}

MEAL_TEXT = {
    "breakfast": "Время завтрака, сэр.",
    "lunch": "Обед по расписанию, сэр.",
    "dinner": "Время ужина, сэр.",
    "food_off": "Режим питания нарушать нельзя, сэр. Сейчас не время приёма пищи.",
}

def current_meal(now=None):
    now = now or datetime.now()
    minutes = now.hour * 60 + now.minute
    for name, ((h1, m1), (h2, m2)) in MEALS.items():
        if h1 * 60 + m1 <= minutes < h2 * 60 + m2:
            return name
    return None

def act_stretch():
    say_file("stretch", "Пора размяться, сэр. Уровень вашей активности критически снизился.")

def act_coffee():
    say_file("coffee", "Сэр, объявляю перерыв на кофе. Системы переведены в режим ожидания.")

def act_rest():
    say_file("rest", "Разумное решение, сэр. Небольшая пауза повысит эффективность.")

def act_water():
    say_file("water", "Рекомендую выпить стакан чистой воды, сэр.")

def act_eyes():
    say_file("eyes", "Сэр, оторвитесь от монитора и сделайте гимнастику для глаз.")

def act_air():
    say_file("air_room", "Датчики фиксируют духоту. Сэр, откройте окно для притока кислорода.")

def act_food():
    meal = current_meal() or "food_off"
    say_file(meal, MEAL_TEXT[meal])