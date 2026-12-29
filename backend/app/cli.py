import asyncio
import secrets
import signal
import subprocess
import sys
import time
import typer
from argon2 import PasswordHasher
from rich.console import Console
from rich.panel import Panel

app = typer.Typer(
    help="Relayn CLI: Operational management, secret generation, and password hashing.",
    no_args_is_help=True,
)
console = Console()
ph = PasswordHasher()


@app.command()
def generate_secret():
    """Generate a cryptographically secure 32-byte hex secret for RELAYN_SESSION_SECRET."""
    secret = secrets.token_hex(32)
    console.print(Panel(
        f"[bold green]{secret}[/bold green]",
        title="Generated Session Secret (AES-256-GCM)",
        subtitle="Set this as RELAYN_SESSION_SECRET in your .env",
    ))


@app.command()
def hash_password(
    password: str = typer.Option(
        None,
        "--password",
        "-p",
        prompt=True,
        hide_input=True,
        confirmation_prompt=True,
        help="Owner password to hash with Argon2id",
    )
):
    """Hash a password using Argon2id for RELAYN_PASSWORD_HASH."""
    if not password:
        console.print("[bold red]Password cannot be empty.[/bold red]")
        raise typer.Exit(code=1)

    password_hash = ph.hash(password)
    console.print(Panel(
        f"[bold green]{password_hash}[/bold green]",
        title="Argon2id Password Hash",
        subtitle="Set this as RELAYN_PASSWORD_HASH in your .env",
    ))


@app.command()
def verify_password(
    password: str = typer.Option(..., prompt=True, hide_input=True),
    hash_to_verify: str = typer.Option(..., prompt=True),
):
    """Verify if a plaintext password matches an existing Argon2id hash."""
    try:
        ph.verify(hash_to_verify, password)
        console.print("[bold green]Password verified successfully![/bold green]")
    except Exception:
        console.print("[bold red]Verification failed! Password does not match hash.[/bold red]")
        raise typer.Exit(code=1)


@app.command()
def brief(
    share: bool = typer.Option(False, "--share", help="Leave out companies, people and roles"),
):
    """Print today's brief as Markdown."""
    from app.core.clock import resolve_owner_timezone
    from app.db.session import async_session_factory
    from app.services.brief import build_brief, render_markdown

    async def run() -> str:
        async with async_session_factory() as session:
            result = await build_brief(session)
            return render_markdown(result, await resolve_owner_timezone(session), private=not share)

    # Plain print keeps the output clean for piping into a file
    print(asyncio.run(run()))


@app.command()
def seed_demo(
    replace: bool = typer.Option(False, "--replace", help="Delete existing demo records first"),
):
    """Fill an empty database with a fictional job search, to try Relayn or show it to someone."""
    from app.demo import DemoRefusedError, seed_demo_data

    try:
        count = asyncio.run(seed_demo_data(replace=replace))
    except DemoRefusedError as e:
        console.print(f"[bold red]{e}[/bold red]")
        raise typer.Exit(code=1)
    console.print(f"[bold green]Added {count} fictional opportunities.[/bold green]")


@app.command()
def mcp_config():
    """Print the settings that connect the Claude desktop app to Relayn on this computer."""
    import json

    # The interpreter of this environment, so the Claude app does not have to find uv
    server = {"command": sys.executable, "args": ["-m", "app.mcp_server"]}
    print(json.dumps({"mcpServers": {"relayn": server}}, indent=2))


@app.command()
def up(
    port: int = typer.Option(8000, help="Port of the API and, when built, the web app"),
    migrate: bool = typer.Option(True, help="Apply database migrations first"),
):
    """Start the API and the background worker together. Press Ctrl+C to stop both."""
    from app.core.config import BACKEND_DIR
    from app.main import FRONTEND_DIST

    if migrate:
        if subprocess.run([sys.executable, "-m", "alembic", "upgrade", "head"], cwd=BACKEND_DIR).returncode:
            console.print("[bold red]Migrations failed. Is PostgreSQL running, and is DATABASE_URL right?[/bold red]")
            raise typer.Exit(code=1)

    commands = {
        "API": [sys.executable, "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", str(port)],
        "Worker": [sys.executable, "-m", "app.worker"],
    }
    processes = {name: subprocess.Popen(cmd, cwd=BACKEND_DIR) for name, cmd in commands.items()}
    if (FRONTEND_DIST / "index.html").is_file():
        console.print(f"[bold green]Relayn is starting at http://localhost:{port}[/bold green]")
    else:
        console.print("[yellow]The web app is not built. Run 'pnpm build' or 'pnpm dev' in frontend/.[/yellow]")
    exit_code = 0

    def stop(*_):
        raise KeyboardInterrupt

    # Also stop both processes when a service manager or a closed terminal ends this command
    signal.signal(signal.SIGINT, stop)
    signal.signal(signal.SIGTERM, stop)
    try:
        while True:
            for name, process in processes.items():
                if process.poll() is not None:
                    console.print(f"[bold red]{name} stopped (code {process.returncode}). Stopping the rest.[/bold red]")
                    exit_code = process.returncode or 1
                    raise KeyboardInterrupt
            time.sleep(1)
    except KeyboardInterrupt:
        pass
    finally:
        for process in processes.values():
            if process.poll() is None:
                process.terminate()
        for process in processes.values():
            try:
                process.wait(timeout=15)
            except subprocess.TimeoutExpired:
                process.kill()
    raise typer.Exit(code=exit_code)


if __name__ == "__main__":
    app()
