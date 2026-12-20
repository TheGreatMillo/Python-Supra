"""Starter files for File → New from template."""

BLANK = '''"""My Python script."""


def main():
    print("Hello from Python Supra!")


if __name__ == "__main__":
    main()
'''

PYGAME = '''"""Pygame starter — works with pygame and pygame-ce.

Arrow keys / WASD to move. Close the window or press Esc to quit.
"""
import pygame

WIDTH, HEIGHT = 960, 540
BACKGROUND = (30, 32, 36)
PLAYER_COLOUR = (90, 170, 255)
SPEED = 320  # pixels per second


def main():
    pygame.init()
    screen = pygame.display.set_mode((WIDTH, HEIGHT))
    pygame.display.set_caption("My Pygame Game")
    clock = pygame.time.Clock()
    font = pygame.font.Font(None, 28)

    position = pygame.Vector2(WIDTH / 2, HEIGHT / 2)
    size = 44

    running = True
    while running:
        dt = clock.tick(60) / 1000  # seconds since last frame

        for event in pygame.event.get():
            if event.type == pygame.QUIT:
                running = False
            elif event.type == pygame.KEYDOWN and event.key == pygame.K_ESCAPE:
                running = False

        keys = pygame.key.get_pressed()
        direction = pygame.Vector2(
            (keys[pygame.K_RIGHT] or keys[pygame.K_d]) - (keys[pygame.K_LEFT] or keys[pygame.K_a]),
            (keys[pygame.K_DOWN] or keys[pygame.K_s]) - (keys[pygame.K_UP] or keys[pygame.K_w]),
        )
        if direction.length_squared() > 0:
            direction = direction.normalize()
        position += direction * SPEED * dt
        position.x = max(size / 2, min(WIDTH - size / 2, position.x))
        position.y = max(size / 2, min(HEIGHT - size / 2, position.y))

        screen.fill(BACKGROUND)
        player = pygame.Rect(0, 0, size, size)
        player.center = (round(position.x), round(position.y))
        pygame.draw.rect(screen, PLAYER_COLOUR, player, border_radius=10)
        label = font.render(f"FPS {clock.get_fps():.0f}", True, (150, 156, 166))
        screen.blit(label, (12, 10))
        pygame.display.flip()

    pygame.quit()


if __name__ == "__main__":
    main()
'''

URSINA = '''"""Ursina starter — a tiny 3D scene.

WASD to move the cube, right mouse drag to orbit the camera, scroll to zoom.
"""
from ursina import *

app = Ursina(title="My Ursina Game")

ground = Entity(model="plane", scale=24, color=color.dark_gray, texture="white_cube", texture_scale=(24, 24))
player = Entity(model="cube", color=color.azure, y=0.5)
Text("WASD to move", origin=(0, 0), y=0.45)


def update():
    speed = 5 * time.dt
    player.x += (held_keys["d"] - held_keys["a"]) * speed
    player.z += (held_keys["w"] - held_keys["s"]) * speed
    player.rotation_y += 60 * time.dt


EditorCamera()
app.run()
'''

TEMPLATES = {
    "Blank script": ("main.py", BLANK),
    "Pygame game": ("game.py", PYGAME),
    "Ursina 3D game": ("game3d.py", URSINA),
}
