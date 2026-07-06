import os
import sys
import uvicorn
from dotenv import load_dotenv

# Load env variables
load_dotenv()

def main():
    print("=" * 60)
    print("            OPTIONS FLOW DETECTIVE & ANALYZER")
    print("=" * 60)
    print("Status:")
    print("  - Database initialization... [Automatic at startup]")
    print("  - Historical data seeding (90 days)... [Automatic if DB empty]")
    print("  - ML Model training (K-Means & RandomForest)... [Automatic if DB empty]")
    print("\nRunning web application:")
    print("  - Dashboard URL: http://127.0.0.1:8000")
    print("  - API Documentation: http://127.0.0.1:8000/docs")
    print("=" * 60)
    
    # Run uvicorn server
    uvicorn.run(
        "backend.main:app",
        host=os.getenv("HOST", "127.0.0.1"),
        port=int(os.getenv("PORT", 8000)),
        reload=True
    )

if __name__ == "__main__":
    main()
