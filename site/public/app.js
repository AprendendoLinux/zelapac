// botão "copiar" nos blocos de comando
document.querySelectorAll('pre').forEach(function (pre) {
  var text = pre.innerText.trim();
  var b = document.createElement('button');
  b.className = 'copy'; b.type = 'button'; b.textContent = 'copiar';
  b.onclick = function () {
    navigator.clipboard.writeText(text).then(function () { b.textContent = 'copiado!'; setTimeout(function () { b.textContent = 'copiar'; }, 1500); });
  };
  pre.appendChild(b);
});
