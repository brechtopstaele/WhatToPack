// Suggestions under the destination field. The field stays a normal text box:
// without suggestions the typed name is submitted and looked up by the server.
(function () {
  const box = document.querySelector(".place-search");
  if (!box) return;
  const input = box.querySelector("input[name=destination]");
  const lat = box.querySelector("input[name=destination_lat]");
  const lon = box.querySelector("input[name=destination_lon]");
  const country = box.querySelector("input[name=destination_country]");
  const list = box.querySelector(".place-results");

  let places = [];
  let active = -1;
  let timer = null;
  let request = null;

  function close() {
    list.hidden = true;
    active = -1;
    input.setAttribute("aria-expanded", "false");
    input.removeAttribute("aria-activedescendant");
  }

  function cancel() {
    clearTimeout(timer);
    if (request) request.abort();
  }

  function highlight(index) {
    active = index;
    [...list.children].forEach((li, i) => li.setAttribute("aria-selected", String(i === index)));
    if (list.children[index]) {
      input.setAttribute("aria-activedescendant", list.children[index].id);
      list.children[index].scrollIntoView({ block: "nearest" });
    }
  }

  function choose(index) {
    cancel();
    const place = places[index];
    input.value = place.label;
    lat.value = place.lat;
    lon.value = place.lon;
    country.value = place.country;
    close();
  }

  function show(found) {
    places = found;
    list.replaceChildren(...places.map((place, i) => {
      const li = document.createElement("li");
      li.id = `destination_result_${i}`;
      li.setAttribute("role", "option");
      li.setAttribute("aria-selected", "false");
      li.textContent = place.label;
      // mousedown comes before the field loses focus
      li.addEventListener("mousedown", (e) => { e.preventDefault(); choose(i); });
      return li;
    }));
    active = -1;
    input.removeAttribute("aria-activedescendant");
    list.hidden = places.length === 0;
    input.setAttribute("aria-expanded", String(places.length > 0));
  }

  async function search(query) {
    request = new AbortController();
    try {
      const res = await fetch(`${box.dataset.placesUrl}?q=${encodeURIComponent(query)}`, { signal: request.signal });
      const data = await res.json();
      show(data.places || []);
    } catch (err) {
      if (err.name !== "AbortError") close();
    }
  }

  input.addEventListener("input", () => {
    lat.value = lon.value = country.value = ""; // the text no longer matches the chosen place
    cancel();
    const query = input.value.trim();
    if (query.length < 2) { close(); return; }
    timer = setTimeout(() => search(query), 250);
  });

  input.addEventListener("keydown", (e) => {
    if (list.hidden) return;
    if (e.key === "ArrowDown") { e.preventDefault(); highlight((active + 1) % places.length); }
    else if (e.key === "ArrowUp") { e.preventDefault(); highlight((active <= 0 ? places.length : active) - 1); }
    else if (e.key === "Enter" && active >= 0) { e.preventDefault(); choose(active); }
    else if (e.key === "Escape") close();
  });

  input.addEventListener("blur", () => { cancel(); close(); });
})();
