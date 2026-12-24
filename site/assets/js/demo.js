// The demo page: what the visitor chose goes to the program, and the program's answer goes on the page.
// No rule of the check is here. The check is the package provero/ of this commit, run through
// site/demo.py by CPython compiled to WebAssembly (Pyodide); this site serves both.
(function () {
  "use strict";
  const HOME = "/provero"; // folders of the program's own file system, inside the page's memory
  const VISITOR = "/files";
  const byId = (id) => document.getElementById(id);
  const form = byId("check");
  const fields = form.elements;
  const button = form.querySelector("button[type=submit]");
  const parts = form.querySelectorAll("[data-for]");
  let program = null; // loads once, on the first check
  let written = []; // the visitor's files of the last check
  let links = []; // the report and the protocol of the last answer

  function choose() {
    for (const part of parts) {
      part.hidden = part.dataset.for !== fields.package.value;
      part.disabled = part.hidden; // a hidden field is neither required nor sent
    }
  }

  // --- the program ---

  async function load() {
    const python = new URL(form.dataset.python, document.baseURI).href;
    const { loadPyodide } = await import(python + "pyodide.mjs");
    const [runtime, archive] = await Promise.all([
      loadPyodide({ indexURL: python }),
      fetch(form.dataset.program).then((response) => {
        if (!response.ok) throw new Error("the program: " + response.status);
        return response.arrayBuffer();
      }),
    ]);
    runtime.unpackArchive(archive, "zip", { extractDir: HOME });
    closeNetwork();
    const answer = runtime.runPython(
      `import os, sys\nos.chdir("${HOME}")\nsys.path.insert(0, "${HOME}")\nimport demo\ndemo.answer`
    );
    return { files: runtime.FS, answer: (request) => JSON.parse(answer(JSON.stringify(request))) };
  }

  // From here on the page can reach nothing, this site included. A policy added to a page only narrows
  // what it may do, and a script cannot take it back.
  function closeNetwork() {
    const policy = document.createElement("meta");
    policy.httpEquiv = "Content-Security-Policy";
    policy.content = "connect-src 'none'; script-src 'wasm-unsafe-eval'; img-src data:";
    document.head.append(policy);
  }

  // --- what to check: the options of `provero audit`, in the names of site/demo.py ---

  async function request(files) {
    for (const path of written.splice(0)) files.unlink(path);
    const write = (folder, name, content) => {
      const path = `${VISITOR}/${folder}/${name}`;
      files.mkdirTree(`${VISITOR}/${folder}`);
      files.writeFile(path, content);
      written.push(path);
      return path;
    };
    const edited = (field) => field.value !== field.defaultValue;
    const chosen = { package: fields.package.value };
    if (chosen.package === "overpaid" && edited(fields.act)) {
      chosen.acts = [write("acts", "act.xml", fields.act.value)];
    }
    if (chosen.package === "letter") {
      chosen.account_source = fields.account_source.value;
      if (edited(fields.letter)) chosen.supplement = write("letter", "letter.txt", fields.letter.value);
    }
    if (chosen.package === "own") {
      const taken = async (field) => {
        const paths = [];
        for (const file of fields[field].files) {
          paths.push(write(field, file.name, new Uint8Array(await file.arrayBuffer())));
        }
        return paths;
      };
      [chosen.estimate] = await taken("estimate");
      chosen.acts = await taken("acts");
      [chosen.journal] = await taken("journal");
      chosen.no_prior_acts = fields.no_prior_acts.checked;
      for (const field of ["known_acts", "vat_rate", "accepted_on", "ks6a_before"]) chosen[field] = fields[field].value;
    }
    return chosen;
  }

  // --- its answer ---

  function show(answer) {
    for (const link of links.splice(0)) URL.revokeObjectURL(link);
    byId("answer-body").innerHTML = answer.html; // the program writes it and escapes every text of a file
    byId("answer-origin").textContent = "Посчитан в вашем браузере.";
    byId("command").textContent = answer.command;
    byId("answer-files").hidden = !answer.report; // a file that was not read has no report
    if (!answer.report) return;
    const link = (text, type) => {
      const url = URL.createObjectURL(new Blob([text], { type: type + ";charset=utf-8" }));
      links.push(url);
      return url;
    };
    byId("open-report").href = byId("save-report").href = link(answer.report, "text/html");
    byId("save-protocol").href = link(answer.protocol, "application/json");
  }

  const say = (text) => {
    byId("status").textContent = text;
  };
  // The check keeps the page busy, so the line that says so has to be on the screen before it starts.
  const drawn = () => new Promise((done) => requestAnimationFrame(() => setTimeout(done)));

  async function check() {
    button.disabled = true;
    let failure =
      "Программа не запустилась: её не удалось скачать, или браузер слишком старый. Обновите страницу и " +
      "попробуйте ещё раз. Ниже остаётся прежний ответ.";
    try {
      if (!program) say("Скачиваю программу и Python…");
      program = program || load();
      const { files, answer } = await program;
      failure =
        "Программа остановилась, не закончив проверку. Обновите страницу или проверьте файлы на своём " +
        "компьютере командой ниже.";
      say("Проверяю…");
      await drawn();
      show(answer(await request(files)));
      say(byId("answer-body").querySelector(".verdict").textContent + ". Подробности ниже.");
      byId("answer").scrollIntoView({ block: "start" });
    } catch (error) {
      console.error(error);
      say(failure);
    }
    button.disabled = false;
  }

  form.addEventListener("change", (event) => {
    if (event.target === fields.journal && fields.journal.files.length) {
      fields.no_prior_acts.checked = false;
    } else if (event.target === fields.no_prior_acts && fields.no_prior_acts.checked) {
      fields.journal.value = "";
    }
    choose();
    // The answer below stays until the next check, so the line above it must not speak for the new choice.
    if (program && event.target.name === "package") say("Ниже ответ на прошлую проверку.");
  });
  form.addEventListener("submit", (event) => {
    event.preventDefault();
    check();
  });
  window.addEventListener("pageshow", choose); // the browser may bring back the choice of the last visit
  choose();
})();
