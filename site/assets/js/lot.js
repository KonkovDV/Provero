// The page of the lot. The visitor marks the works he overstated and the way the customer chooses what
// to measure. Every answer is in the page: site/lot.py worked them out when the site was built.
(function () {
  "use strict";
  const byId = (id) => document.getElementById(id);
  const { days, sets, ways } = JSON.parse(byId("game-data").textContent);
  const marks = document.querySelectorAll("#game input[name=work]");
  const choices = document.querySelectorAll("#game input[name=way]");
  const squares = Array.from(document.querySelectorAll("#calendar i:not(.gap)"));
  const slider = byId("day");
  let looked = -1; // the day the visitor looks at, once there is one

  // A set of works is a number: 1 for the first work, 2 for the second, 4 for the third, 8 for the fourth.
  const plan = () => Array.from(marks).reduce((sum, box) => sum + (box.checked ? Number(box.value) : 0), 0);
  const way = () => Array.from(choices).find((choice) => choice.checked).value;
  const measured = (name, day) => parseInt(ways[name].measured[day], 16);

  function show() {
    const name = way();
    const overstated = plan();
    const [tone, verdict, about, year] = ways[name].answers[overstated];
    byId("verdict").className = "verdict " + tone;
    byId("verdict").textContent = verdict;
    byId("about").textContent = about;
    byId("year").textContent = year;
    squares.forEach((square, day) => {
      const found = (measured(name, day) & overstated) !== 0;
      square.classList.toggle("found", found);
      square.classList.toggle("missed", overstated !== 0 && !found);
    });
    if (looked >= 0) showDay();
  }

  function showDay() {
    const name = way();
    const overstated = plan();
    const [day, usd, eur, cny] = days[looked];
    const drawn = measured(name, looked);
    const how = {
      dearest: `${day} измерили бы ${sets[drawn]}, как и в любой другой день`,
      random: `${day} наугад взяли бы ${sets[drawn]}`,
      lot: `${day}: доллар ${usd}\u00a0₽, евро ${eur}\u00a0₽, юань ${cny}\u00a0₽. Жребий выбрал бы ${sets[drawn]}`,
    }[name];
    const passed = overstated ? "приписка прошла бы" : "всё сошлось бы с актом";
    byId("drawn").textContent = `${how}, и ${drawn & overstated ? "вы попались бы" : passed}.`;
    slider.setAttribute("aria-valuetext", day);
  }

  function look(day) {
    if (day === looked) return;
    if (looked >= 0) squares[looked].classList.remove("looked");
    looked = day;
    squares[day].classList.add("looked");
    slider.value = String(day);
    showDay();
  }

  for (const input of [...marks, ...choices]) input.addEventListener("change", show);
  byId("best").addEventListener("click", () => {
    const best = ways[way()].best;
    for (const box of marks) box.checked = (best & Number(box.value)) !== 0;
    show();
  });
  slider.addEventListener("input", () => look(Number(slider.value)));
  // A move of the pointer, not «pointerover»: the browser sends that one when the page moves under it.
  for (const event of ["pointermove", "click"]) {
    byId("calendar").addEventListener(event, ({ target }) => {
      const day = squares.indexOf(target);
      if (day >= 0) look(day);
    });
  }
  show(); // a browser that reloads the page may keep the visitor's choice
})();
