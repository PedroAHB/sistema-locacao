// Liga ou desliga o bloco da exceção de estoque (Calculadora e novo relatório).
// (Antes ficava dentro de app/templates/_excecao_estoque.html; foi para um arquivo próprio na Fase 6.)
// liga ou desliga o bloco da exceção de estoque; o servidor (?estoque=1) deixa ligado
function excecaoEstoque(mostrar){
  const bloco = document.getElementById('bloco-excecao-estoque');
  if(!bloco) return;
  const ligado = mostrar || bloco.dataset.servidor === '1';
  bloco.style.display = ligado ? '' : 'none';
  bloco.querySelectorAll('input').forEach(function(el){ el.disabled = !ligado; el.required = ligado; });
}
