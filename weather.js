const params = new URLSearchParams(location.search);
const selected = params.get("city");
const jsonOnly = params.get("format") === "json";

if (selected !== null) {
  const status = document.createElement("p");
  status.setAttribute("role", "status");
  status.textContent = "Loading weather…";
  document.querySelector("form").after(status);
  try {
    const runtimeUrl = "https://cdn.jsdelivr.net/pyodide/v0.29.3/full/";
    const { loadPyodide } = await import(runtimeUrl + "pyodide.mjs");
    const python = await loadPyodide({ indexURL: runtimeUrl });
    const assets = ["cities.jsonl", "weather.py", "render.py", "template.html"];
    await Promise.all([
      python.loadPackage("Jinja2"),
      ...assets.map(async name => {
        const response = await fetch(new URL(name, import.meta.url));
        if (!response.ok) throw new Error("Missing weather component " + name);
        python.FS.writeFile(name, await response.text());
      }),
    ]);
    python.globals.set("selected_city", selected);
    python.globals.set("json_only", jsonOnly);
    const result = await python.runPythonAsync("from render import render\nawait render(selected_city, json_only)");
    if (jsonOnly) {
      const pre = document.createElement("pre");
      pre.textContent = result;
      document.querySelector("main").replaceChildren(pre);
    } else {
      const page = new DOMParser().parseFromString(result, "text/html");
      document.querySelector("main").replaceWith(page.querySelector("main"));
      document.querySelector(".weather-wallpaper").src = page.querySelector(".weather-wallpaper").getAttribute("src");
      document.dispatchEvent(new Event("weather-page-rendered"));
    }
  } catch (error) {
    console.error(error);
    status.classList.add("error");
    status.textContent = "Weather is temporarily unavailable. Please try again.";
  }
}
