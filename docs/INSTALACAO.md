# Instalação do SmartScanner v1.0.0

## Requisitos

- Debian 13 (trixie) amd64, systemd, acesso root/sudo, internet para GitHub, PyPI e repositórios Debian.
- Um ou mais RTL-SDR com seriais únicos. RTL-SDR Blog V4 validado em instalação limpa; outros modelos dependem do tuner e driver.
- Ambiente de referência: VM VirtualBox, 1 vCPU e 2 GiB de RAM para instalar e testar com um RTL; disco de 20 GiB. Para mais receptores, reserve CPU, RAM, USB e espaço para gravações conforme carga real. Não é dimensionamento garantido.
- No VirtualBox configure controlador xHCI (USB 3.0), filtro/passthrough USB e rede bridge (ou outra rede privada acessível ao cliente). Verifique com `lsusb -t`.

## Servidor novo

Execute em terminal interativo. Se estiver conectado como root, omita sudo.

```bash
sudo apt update
sudo apt install -y git
git clone --branch v1.0.0 --depth 1 https://github.com/py2pe/SmartScanner.git
cd SmartScanner
sudo bash install.sh --jobs 1
sudo systemctl enable --now sdr-smartscanner
sudo systemctl status sdr-smartscanner --no-pager
```

O instalador compila os motores externos com fontes fixadas, executa regressão e um ensaio DMR offline com quatro canais, pede senha de admin (12 a 128 caracteres ASCII permitidos) e lista dispositivos USB. Não inicia o serviço antes do comando explícito e não grava nada até configurar permissões. O tempo de compilação depende do processador e da rede. As dependências permanecem sob os termos de seus autores; [licenças](LICENCAS.md).

Abra a URL que o instalador mostrou, inclusive a partir de outro computador da LAN. Entre como **admin** com a senha escolhida. Nenhum receptor fictício é cadastrado. A porta padrão é 5000. O endereço é um IPv4 RFC1918 atribuído ao servidor escolhido automaticamente; se ambíguo, fallback para 127.0.0.1. Para selecionar o IP e a porta: `sudo bash install.sh --bind IP_PRIVADO --port 5000 --jobs 1` (substitua IP_PRIVADO por endereço atribuído). `--local` restringe ao loopback. Configure IP estável/reserva DHCP. Não há abertura automática de firewall/roteador. Use LAN confiável, VPN ou HTTPS; HTTP Basic não cifra credenciais. Não exponha a aplicação diretamente à internet.

**Instalação existente?** Não execute install.sh novamente. Consulte [atualização](ATUALIZACAO.md).

## Editor único: faixas, protocolos e gravação

1. Em **Receptores**, clique **Adicionar receptor USB**, selecione o dispositivo identificado pelo serial único. Para um cadastrado, clique **Editar faixas e gravação**.
2. Informe os intervalos em MHz (uma linha por faixa ou separados por vírgula ou ponto e vírgula).
3. Marque os protocolos que deseja em cada faixa.
4. Em cada faixa, selecione **Varredura + gravação** ou **Somente varredura**. O botão **Gravar em todas as faixas** seleciona gravação em todas as faixas exibidas.
5. Confirme, no mesmo formulário, que tem autorização para gravar nas faixas e protocolos selecionados. Clique em **Salvar faixas** (ou Adicionar e reiniciar). O modo gravação só é ativado após confirmação e gravação válida da configuração.

Não há uma segunda tela de cadastro de autorizações. A seleção da faixa já define o limite de varredura e, quando autorizada, de gravação de voz clara e validada. Faixas antigas sem autorização não são ampliadas pelo upgrade. Se houver autorização anterior específica ou parcial, aparece a opção de mantê-la restrita. Para somente varredura, é possível desativar a gravação da faixa mesmo que outra RTL sobreposta continue autorizada a gravar.

Exemplos de topologia (somente cadastre faixas permitidas):

| Receptores | RTL 1 | RTL 2 | RTL 3 | RTL 4 |
|---|---|---|---|---|
| Um | 148–174;370–380;390–400;450–470 MHz | — | — | — |
| Dois | 148–174;370–380 MHz | 390–400;450–470 MHz | — | — |
| Quatro | 148–174 MHz | 370–380 MHz | 390–400 MHz | 450–470 MHz |

Multifaixa é sequencial no mesmo dispositivo; multicanal permite até quatro portadoras úteis dentro de uma janela RF. O limite compartilhado segue 16 decodificadores. Se houver recepção ativa, o scanner pode permanecer na janela; não garante captar todas as chamadas de bandas distantes. A gravação requer identificação positiva de voz clara, sem tentar quebrar criptografia. A velocidade de varredura pode mudar quando a classificação automática FM/digital está ativa.

O cartão do receptor apresenta a faixa atual destacada e o modo **Gravação autorizada**, **Gravação restrita** ou **Somente varredura**. Para desativar todas as gravações de um RTL, use **Somente varrer todas** e salve; autorizações globais antigas sem cobertura serão listadas para confirmação antes da remoção. Editar as faixas fecha a janela do RTL afetado; remover ou adicionar RTL reinicia o serviço todo pelo systemd, preservando gravações já armazenadas.

### Compatibilidade administrativa

O novo campo de cada range, `recording_policy`, aceita `record` (gravação autorizada para os modos daquela faixa), `scan` (sem gravação) ou `legacy` (listas anteriores). Sem esse campo, a configuração é tratada como legacy. O modo `record` não ativa listas automáticas legadas desabilitadas de outros receptores. As listas antigas, prioridades de canais explícitos, conflitos e comandos de manutenção continuam compatíveis; os switches globais legados desabilitam somente suas listas antigas. Para desativar a gravação por faixa, edite a faixa via web. Uma edição concorrente exige reabrir o formulário.

## USB e RF

No VirtualBox use xHCI USB 3.0 e passthrough. Não execute rtl_test com o scanner em execução. A saturação de RF pode impedir gravação mesmo com portadora visível: reduza o ganho RF (por exemplo 28 → 8,7 dB no V4), reduza a potência do transmissor de teste e aumente a distância. Clipping 0% não prova ausência de saturação analógica.

## Primeiros testes e manutenção

Confirme que a faixa ativa muda durante a varredura e que a recepção e as permissões correspondem ao seu ambiente autorizado. Teste primeiro em modo clássico, com sinal próprio de teste e potência adequada. Em **Tempos de varredura e modo multicanal**, ative o multicanal (beta) e ajuste o número de canais, começando com dois. Aumente conforme CPU, qualidade e memória. Consulte [operação e manutenção](OPERACAO.md), [arquitetura](ARQUITETURA.md) e [validação](VALIDACAO.md).
