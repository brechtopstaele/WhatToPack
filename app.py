import os

from flask_migrate import upgrade

from whattopack import create_app

app = create_app()

if __name__ == "__main__":
    with app.app_context():
        upgrade()  # create or update the database
    app.run(debug=os.environ.get("FLASK_DEBUG") == "1")
