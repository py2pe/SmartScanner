# Atualização para SmartScanner v1.0.0

Para instalações existentes **v0.9.4 beta ou v0.9.5 RC1, RC2 ou RC3**, com os motores homologados. Instalações mais antigas devem primeiro seguir a atualização específica da versão. Não execute o instalador limpo por cima de uma instalação existente.

Antes de atualizar, faça backup privado e, se for VM, snapshot. Reserve janela de manutenção: o serviço será interrompido. A sequência de atualização foi homologada entre os candidatos RC; a atualização direta da v0.9.4 para v1.0.0 não foi ensaiada em RF real. O script valida o ambiente e aborta se a regressão ou o ensaio offline falhar.

```bash
sudo bash /opt/sdr-smartscanner/backup.sh /root/smartscanner-pre-v100.tar.gz
git clone --branch v1.0.0 --depth 1 https://github.com/py2pe/SmartScanner.git SmartScanner-v1.0.0
cd SmartScanner-v1.0.0
sudo bash upgrade-1.0.sh
```

O script preserva motor, banco, WAV, usuários, seriais, IP, autorização e configuração. Executa testes em diretórios temporários, guarda aplicação/configuração anteriores e tenta rollback automático se a inicialização falhar. Não amplia autorizações automaticamente. As faixas legadas continuam compatíveis. Não usa o instalador limpo e não recompila o DSP.

Após atualizar, faça Ctrl+F5, confirme a versão, as faixas e permissões, as gravações existentes e teste RF próprio autorizado. Verifique `systemctl status sdr-smartscanner` e `journalctl -u sdr-smartscanner -n 100 --no-pager`. Se necessário, volte ao snapshot. Sem snapshot, pare o serviço, preserve a aplicação e os dados atuais separadamente e utilize o backup da aplicação/configuração informado pelo script; para restauração completa consulte [backup e restauração](OPERACAO.md). Nunca publique o arquivo de backup.
