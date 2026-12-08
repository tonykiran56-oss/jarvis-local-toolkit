import keyboard
from jarvis_audio import say_file

def act_pause_music():
    """Пауза / продолжение воспроизведения"""
    keyboard.send("play/pause media")
    say_file("ack_gotovo", "Готово, сэр.")

def act_next_track():
    """Следующий трек"""
    keyboard.send("next track")
    say_file("ack_gotovo", "Следующий трек.")

def act_prev_track():
    """Предыдущий трек"""
    keyboard.send("previous track")
    say_file("ack_gotovo", "Предыдущий трек.")

def act_volume_up_media():
    """Громче (системная громкость)"""
    from winctl import change_volume
    change_volume(+5)
    say_file("ack_gotovo", "Готово, сэр.")

def act_volume_down_media():
    """Тише (системная громкость)"""
    from winctl import change_volume
    change_volume(-5)
    say_file("ack_gotovo", "Готово, сэр.")