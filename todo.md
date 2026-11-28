
Let's talk about environments. I noticed there's a .venv in here. Is that made from python venv or uv? What kind of environment is necessary to run this? Can we make such an environment reproducible? Since this involves native libraries (OpenGL, QT, pdal), I would think we're in conda territory, not python venvs, right?

Add an AGENTS.md file that explains the high-level goal of the project (ML using point cloud foundation models to identify cave entrances), the structure of the code including the point cloud viewer feature we made, so any agent can work on it. 

Add the following in the AGENTS.md file: it would be nice if the point cloud viewer were cross platform (I plan on sharing the viewer later), it's not absolutely necessary, and you should feel empowered to make something onyl work on linux if it gives us performance/simplicity or something else good.