import subprocess


def copy_to_clipboard(text: str) -> bool:
    commands = (["pbcopy"], ["xclip", "-selection", "clipboard"], ["clip"])
    for command in commands:
        try:
            subprocess.run(command, input=text, text=True, check=True, timeout=2)
            return True
        except (FileNotFoundError, subprocess.SubprocessError):
            continue
    return False
