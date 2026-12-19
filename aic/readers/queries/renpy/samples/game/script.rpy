define e = Character("Eileen")
default score = 0

init python:
    def award(points):
        return points * 2

    class Bag:
        def __init__(self):
            self.items = []

transform slide_in:
    xalign 0.0
    linear 0.5 xalign 0.5

screen hud(points):
    text "Score: [points]"
    textbutton "Skip" action Jump("ending")
    use clock

screen clock:
    text "12:00"

label start:
    e "Let's jump right in."
    $ score = award(3)
    show eileen at slide_in
    call screen hud(score)
    call middle
    jump ending

label middle:
    e "The middle."
    return

label ending:
    e "The end."
    return
