"use strict";

const ArenaFixture = (() => {
  const columns = 18;
  const rows = 32;
  const tiles = columns * rows;
  const unit = 20;
  const cards = [
    { name: "Cannon", cost: 3, anywhere: false },
    { name: "Musketeer", cost: 4, anywhere: false },
    { name: "Ice Golem", cost: 2, anywhere: false },
    { name: "Fireball", cost: 4, anywhere: true }
  ];
  const towers = [
    [3, 6], [14, 6], [8, 2],
    [3, 25], [14, 25], [8, 29]
  ];
  const scenarios = {
    bridge: {
      elixir: 2,
      required: 0,
      threat: "The heavy ground push crosses the left bridge.",
      // Each tuple contains the preview's peak column, row, and raw action weight.
      peaks: [[8, 19, 12], [6, 22, 2.1], [6, 19, 2.4], [4, 13, 1.8]],
      enemies: [{ x: 3, y: 15, label: "G", size: 11 }, { x: 4, y: 12, label: "S", size: 8 }]
    },
    air: {
      elixir: 3,
      required: 1,
      threat: "An air unit approaches the right lane.",
      peaks: [[10, 21, 1.8], [11, 22, 12], [13, 19, 1.2], [14, 13, 2.1]],
      enemies: [{ x: 14, y: 13, label: "A", size: 11 }, { x: 13, y: 10, label: "S", size: 8 }]
    }
  };
  function validTile(card, x, y) {
    if (card.anywhere) return true;
    const home = y >= 17 && y < 31;
    const occupied = towers.some(([tx, ty]) => Math.abs(tx - x) <= 1 && Math.abs(ty - y) <= 1);
    return home && !occupied;
  }

  function fixtureScores(scenario, available) {
    const waitWeight = 4.5;
    let bestWeight = waitWeight;
    let action = 0;
    let total = waitWeight;

    const slots = cards.map((card, slot) => {
      const weights = new Float32Array(tiles);
      let mass = 0;
      if (available >= card.cost) {
        const [peakX, peakY, peakWeight] = scenario.peaks[slot];
        for (let y = 0; y < rows; y++) {
          for (let x = 0; x < columns; x++) {
            if (!validTile(card, x, y)) continue;
            const tile = y * columns + x;
            const distance = (x - peakX) ** 2 + (y - peakY) ** 2;
            const weight = distance === 0 ? peakWeight : .8 * Math.exp(-distance / 5);
            weights[tile] = weight;
            mass += weight;
            if (weight > bestWeight) {
              bestWeight = weight;
              action = 1 + slot * tiles + tile;
            }
          }
        }
      }
      total += mass;
      return { weights, mass };
    });
    return { action, slots, total, waitWeight };
  }

  function drawBoard(canvas, scenario, slots, action, overlay = "placement", inspected = null) {
    const ctx = canvas.getContext("2d");
    if (!ctx) return;
    const slot = slots ?? { mass: 0 };
    const peak = slot.mass ? Math.max(...slot.weights) : 0;
    const height = rows * unit;
    const width = columns * unit;
    const river = 15 * unit;

    ctx.fillStyle = "#203328";
    ctx.fillRect(0, 0, width, height);
    ctx.fillStyle = "#182820";
    ctx.fillRect(0, 0, width, river);

    for (let y = 0; y < rows; y++) {
      for (let x = 0; x < columns; x++) {
        if (y === 15 || y === 16) continue;
        ctx.fillStyle = (x + y) % 2 ? "#d5ecce0a" : "#071b120a";
        ctx.fillRect(x * unit, y * unit, unit, unit);
      }
    }
    ctx.strokeStyle = "#a4c8a82b";
    ctx.lineWidth = 1;
    ctx.beginPath();
    for (let x = 1; x < columns; x++) {
      ctx.moveTo(x * unit + .5, 0);
      ctx.lineTo(x * unit + .5, height);
    }
    for (let y = 1; y < rows; y++) {
      ctx.moveTo(0, y * unit + .5);
      ctx.lineTo(width, y * unit + .5);
    }
    ctx.stroke();

    ctx.fillStyle = "#284743";
    ctx.fillRect(0, river, width, 2 * unit);
    ctx.strokeStyle = "#9ac8b344";
    ctx.beginPath();
    for (const y of [river + 5, river + 20, river + 35]) {
      ctx.moveTo(0, y);
      ctx.lineTo(width, y);
    }
    ctx.stroke();
    for (const x of [3, 14]) {
      ctx.fillStyle = "#a78963";
      ctx.fillRect((x - .5) * unit, river - 3, 2 * unit, 2 * unit + 6);
      ctx.fillStyle = "#6d5941";
      for (let y = river + 4; y < river + 2 * unit; y += 7) {
        ctx.fillRect((x - .5) * unit + 2, y, 2 * unit - 4, 1);
      }
    }

    if (peak) {
      slot.weights.forEach((weight, tile) => {
        if (weight === 0 || (overlay === "placement" && weight < peak * .001)) return;
        const opacity = .17 + .68 * Math.sqrt(weight / peak);
        ctx.fillStyle = overlay === "legal" ? "#9de0b146" : "rgba(250,183,86," + opacity + ")";
        ctx.fillRect((tile % columns) * unit + 1, Math.floor(tile / columns) * unit + 1, unit - 2, unit - 2);
      });
    }

    function center(tile) {
      return [((tile % columns) + .5) * unit, (Math.floor(tile / columns) + .5) * unit];
    }

    function marker(x, y, label, size, fill, edge, tower = false) {
      const [cx, cy] = center(y * columns + x);
      ctx.fillStyle = fill;
      ctx.strokeStyle = edge;
      ctx.lineWidth = 2;
      ctx.beginPath();
      if (tower) ctx.rect(cx - size, cy - size, 2 * size, 2 * size);
      else ctx.arc(cx, cy, size, 0, 2 * Math.PI);
      ctx.fill();
      ctx.stroke();
      ctx.fillStyle = edge;
      ctx.font = "bold 11px Segoe UI, sans-serif";
      ctx.textAlign = "center";
      ctx.textBaseline = "middle";
      ctx.fillText(label, cx, cy);
    }

    towers.forEach(([x, y], index) => {
      const ally = index >= 3;
      const king = index % 3 === 2;
      marker(x, y, king ? "K" : "T", king ? 15 : 12,
        ally ? "#264841" : "#54332d", ally ? "#9de0d4" : "#ff9983", true);
    });
    for (const enemy of scenario.enemies) {
      marker(enemy.x, enemy.y, enemy.label, enemy.size, "#54332d", "#ffaf9c");
    }

    if (action) {
      const [x, y] = center((action - 1) % tiles);
      ctx.strokeStyle = "#ffdc91";
      ctx.lineWidth = 2;
      ctx.strokeRect(x - 8, y - 8, 16, 16);
      ctx.beginPath();
      ctx.arc(x, y, 16, 0, Math.PI * 2);
      ctx.stroke();
    }
    if (inspected !== null) {
      const [x, y] = center(inspected);
      ctx.strokeStyle = "#f7ffe9";
      ctx.lineWidth = 1.5;
      ctx.strokeRect(x - 9, y - 9, 18, 18);
    }
  }

  const preview = document.querySelector("[data-arena-preview]");
  if (preview) {
    const snapshot = fixtureScores(scenarios.bridge, 3);
    drawBoard(preview, scenarios.bridge, snapshot.slots[0], snapshot.action);
  }

  return { cards, columns, rows, scenarios, tiles, fixtureScores, drawBoard };
})();
