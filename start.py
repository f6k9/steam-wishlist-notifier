import subprocess
import sys
import time

def main():
    print("Orchestrator: Starting services...")

    # Start FastAPI on port 8000
    print("Orchestrator: Starting FastAPI WhatsApp Webhook server on port 8000...")
    fastapi_proc = subprocess.Popen(
        ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8000"],
        stdout=sys.stdout,
        stderr=sys.stderr
    )

    # Start Streamlit on port 8501
    print("Orchestrator: Starting Streamlit Dashboard on port 8501...")
    streamlit_proc = subprocess.Popen(
        ["streamlit", "run", "app.py", "--server.port", "8501", "--server.address", "0.0.0.0"],
        stdout=sys.stdout,
        stderr=sys.stderr
    )

    try:
        while True:
            # Check processes status
            if fastapi_proc.poll() is not None:
                print("Orchestrator: FastAPI server has stopped unexpectedly. Exiting...")
                sys.exit(1)
            
            if streamlit_proc.poll() is not None:
                print("Orchestrator: Streamlit dashboard has stopped unexpectedly. Exiting...")
                sys.exit(1)
                
            time.sleep(2)
    except KeyboardInterrupt:
        print("Orchestrator: Shutting down services...")
        fastapi_proc.terminate()
        streamlit_proc.terminate()
        fastapi_proc.wait()
        streamlit_proc.wait()
        print("Orchestrator: All services terminated.")

if __name__ == "__main__":
    main()
