(() => {
  const form = document.getElementById("controls");
  const container = document.getElementById("works");
  const count = document.getElementById("count");
  const back = document.getElementById("back");
  const filterNames = ["group", "stream", "tier", "design", "basis"];
  const norm = value => value.normalize("NFKD").replace(/[\u0300-\u036f]/g,"").toLowerCase();
  const indexed = Array.from(container.children, (el, rank) => ({
    el, rank, year: Number(el.dataset.year), text: norm(el.textContent + " " + el.dataset.doi)
  }));
  let activeSort = "priority";
  let origin = null;

  function update() {
    const terms = norm(form.elements.q.value).trim().split(/\s+/).filter(Boolean);
    const sort = form.elements.sort.value;
    if (sort !== activeSort) {
      const ordered = [...indexed].sort((a,b) => {
        if (sort === "priority") return a.rank - b.rank;
        if (!a.year || !b.year) return Number(!a.year) - Number(!b.year) || a.rank - b.rank;
        return (sort === "new" ? b.year-a.year : a.year-b.year) || a.rank-b.rank;
      });
      container.append(...ordered.map(row=>row.el));
      activeSort = sort;
    }
    let visible = 0;
    for (const row of indexed) {
      const matched = terms.every(t=>row.text.includes(t)) && filterNames.every(name=>
        !form.elements[name].value || row.el.dataset[name] === form.elements[name].value);
      row.el.hidden = !matched;
      if (matched) visible++;
    }
    count.textContent = count.dataset.format.replace("{n}", visible).replace("{total}", indexed.length);
    document.getElementById("no-results").hidden = visible !== 0;
  }
  function reveal(hash, focus) {
    if (!hash.startsWith("#work-")) return;
    const card = document.getElementById(hash.slice(1));
    if (!card) return;
    if (card.hidden) {
      for (const name of ["q",...filterNames]) form.elements[name].value = "";
      update();
    }
    card.scrollIntoView({block:"center"});
    if (focus) card.focus({preventScroll:true});
  }
  form.addEventListener("submit", event=>event.preventDefault());
  form.addEventListener("input", update);
  form.addEventListener("change", update);
  form.addEventListener("reset", ()=>setTimeout(update,0));
  document.addEventListener("click", event=>{
    const link = event.target.closest("a.cite");
    if (!link || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
    event.preventDefault();
    origin = {link, state:Object.fromEntries(new FormData(form)), y:window.scrollY};
    location.hash=link.hash;
    reveal(link.hash,true);
    back.hidden = false;
  });
  back.addEventListener("click", ()=>{
    if (!origin) return;
    const saved=origin;
    for (const [key,value] of Object.entries(saved.state)) form.elements[key].value=value;
    update();
    location.hash=saved.link.id;
    saved.link.focus({preventScroll:true});
    window.scrollTo(0,saved.y);
    back.hidden=true;
    origin=null;
  });
  window.addEventListener("hashchange", ()=>{
    reveal(location.hash,false);
    if (!location.hash.startsWith("#work-")) back.hidden=true;
  });
  update();
  if (location.hash.startsWith("#work-")) reveal(location.hash,false);
})();
