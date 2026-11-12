import os
import sys
import subprocess
try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    pass


def launch_mcpo(port: int, filePath: str):
    command_str = f'uvx --with \"mcp<2\" --with \"fastapi<0.145\" mcpo --port {port} -- .venv/Scripts/python.exe -u {filePath}'

    print(f"Launching MCP server with command:\\n{command_str}\\n")

    try:
        process = subprocess.Popen(command_str, shell=True)
        process.wait()
    except KeyboardInterrupt:
        print("\\nStopping MCP server launcher...")
        process.terminate()
        sys.exit(0)


if __name__ == "__main__":
    launch_mcpo(6565, "main_server.py")