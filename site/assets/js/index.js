// Payback calculator of the home page. Model (scripts/check_site.py repeats it and compares on 32 cases):
//   found     = yearly payments under KS-2 acts × share of overpayment the check finds
//   payback   = 12 × subscription price / found, in months
//   threshold = subscription price / yearly payments: the share at which the subscription pays for itself
(function () {
  var budget = document.getElementById("in-budget");
  var rate = document.getElementById("in-rate");
  var tariffs = document.querySelectorAll("input[name='tariff']");
  if (!budget || !rate || !tariffs.length) return;

  function text(id, value) {
    document.getElementById(id).textContent = value;
  }
  function ru(value, digits) {
    return value.toFixed(digits).replace(".", ",");
  }
  function price() {
    for (var i = 0; i < tariffs.length; i++) {
      if (tariffs[i].checked) return Number(tariffs[i].value);
    }
    return Number(tariffs[0].value);
  }

  function update(announce) {
    var payments = Number(budget.value); // billion RUB a year
    var share = Number(rate.value); // per cent
    var cost = price(); // million RUB a year
    var found = (payments * 1000 * share) / 100; // million RUB a year
    var months = (12 * cost) / found;
    var threshold = (cost / (payments * 1000)) * 100;

    text("val-budget", ru(payments, 1) + "\u00a0млрд\u00a0₽");
    text("val-rate", ru(share, 1) + "\u00a0%");
    text("out-found", ru(found, 1) + "\u00a0млн\u00a0₽");
    text("out-price", ru(cost, 1) + "\u00a0млн\u00a0₽");
    text("out-payback", months > 12 ? "больше года" : ru(months, 1) + "\u00a0мес.");
    text("out-threshold", ru(threshold, 2) + "\u00a0%");
    if (announce) {
      text(
        "roi-summary",
        months > 12
          ? "При этой доле подписка за год не окупается: нужно находить не меньше " + ru(threshold, 2) + " % оплат."
          : "Подписка окупается за " + ru(months, 1) + " мес.; порог — " + ru(threshold, 2) + " % оплат."
      );
    }
  }

  // Numbers follow the slider while it moves; the sentence for screen readers is updated once it stops.
  budget.addEventListener("input", function () { update(false); });
  rate.addEventListener("input", function () { update(false); });
  budget.addEventListener("change", function () { update(true); });
  rate.addEventListener("change", function () { update(true); });
  for (var i = 0; i < tariffs.length; i++) {
    tariffs[i].addEventListener("change", function () { update(true); });
  }
  update(true);
})();
