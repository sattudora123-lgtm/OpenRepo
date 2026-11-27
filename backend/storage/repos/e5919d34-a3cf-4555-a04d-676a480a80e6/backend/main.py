from fastapi import FastAPI
from api.routes import router
from database import init_db

app = FastAPI(title="Sample E-Commerce API")
app.include_router(router)

@app.on_event("startup")
def on_startup():
    init_db()

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8000)
