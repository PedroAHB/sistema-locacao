// Menu "Exportar" das telas de Documentos (CSV, Excel, PDF). O menu é um <details>, que abre e fecha sozinho ao clicar no botão;
// aqui ele ainda fecha ao clicar fora, ao apertar Esc (o foco volta ao botão) e depois de escolher um formato (o arquivo baixa e a tela continua aberta).
(function(){
  var menu = document.getElementById('exportar-relatorio');
  if(!menu) return;
  var botao = menu.querySelector('summary');

  document.addEventListener('click', function(e){
    if(menu.open && !menu.contains(e.target)) menu.open = false;
  });
  document.addEventListener('keydown', function(e){
    if(e.key === 'Escape' && menu.open){
      menu.open = false;
      if(botao) botao.focus();
    }
  });
  menu.addEventListener('click', function(e){
    var escolha = e.target.closest ? e.target.closest('a') : null;
    if(escolha) setTimeout(function(){ menu.open = false; }, 0);
  });
})();
