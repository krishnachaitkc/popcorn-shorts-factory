# Demo app (Streamlit)

A read-only showcase of the system. It runs real parts of the code in `../movie_shorts_system`
on the real job cards in this repo:

- **How it works**: the nine steps and where the job cards stand
- **A video's journey**: pick a real video, see its stages, its fact card drawn by the real
  renderer, and its fact proof re-checked live by the real `fact_report.verify`
- **Try the fact checker**: type a claim, a source and a quote, and see the Checker's rule pass or fail
- **Try the card maker**: type a fact and see the card the renderer draws
- **Channel review**: the first-week diagnosis

It never downloads clips, calls an AI or uploads anything, and it needs no logins.

## Run it on your computer

```bash
pip install -r demo/requirements.txt
streamlit run demo/streamlit_app.py
```

## Put it online (Streamlit Community Cloud, free)

1. Go to <https://share.streamlit.io> and sign in with GitHub.
2. Click **Create app** → **Deploy a public app from GitHub**.
3. Repository: `krishnachaitkc/popcorn-shorts-factory`, branch: `main`,
   main file path: `demo/streamlit_app.py`.
4. Under **Advanced settings**, pick Python **3.12**.
5. Click **Deploy**. The first start takes a few minutes while it installs the packages.

Fonts: DejaVu Sans, bundled in `fonts/` under its own free license (`fonts/DejaVu-LICENSE.txt`).
