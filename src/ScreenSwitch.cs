using System;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.Net;
using System.Net.Sockets;
using System.Text;
using System.Threading.Tasks;
using System.Windows.Forms;

[assembly: System.Reflection.AssemblyTitle("ScreenSwitch")]
[assembly: System.Reflection.AssemblyVersion("0.1.0.0")]

sealed class ScreenSwitch : Form {
    readonly TextBox address = new TextBox(), encoder = new TextBox();
    readonly ComboBox mode = new ComboBox(), profile = new ComboBox();
    readonly Button check = new Button {Text="Перевірити"}, start = new Button {Text="Почати показ"},
        stop = new Button {Text="Зупинити"}, choose = new Button {Text="Обрати…"}, copy = new Button {Text="Копіювати діагностику"};
    readonly Label status = new Label();
    readonly TextBox log = new TextBox();
    readonly string baseDir = AppDomain.CurrentDomain.BaseDirectory;
    readonly string settings = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "ScreenSwitch", "settings.txt");
    Process running;
    bool stopping, closing;
    [STAThread] static void Main() {
        Application.EnableVisualStyles();
        Application.SetCompatibleTextRenderingDefault(false);
        Application.Run(new ScreenSwitch());
    }
    ScreenSwitch() {
        Text="ScreenSwitch · Apple TV 2";
        Font=new Font("Segoe UI",10);
        AutoScaleMode=AutoScaleMode.Font;
        StartPosition=FormStartPosition.CenterScreen;
        MinimumSize=new Size(650,500);
        Size=new Size(730,550);
        BackColor=Color.White;
        var layout=new TableLayoutPanel {Dock=DockStyle.Fill,Padding=new Padding(22),RowCount=9,ColumnCount=3};
        layout.ColumnStyles.Add(new ColumnStyle(SizeType.AutoSize));
        layout.ColumnStyles.Add(new ColumnStyle(SizeType.Percent,100));
        layout.ColumnStyles.Add(new ColumnStyle(SizeType.AutoSize));
        for(int i=0;i<8;i++) layout.RowStyles.Add(new RowStyle(SizeType.AutoSize));
        layout.RowStyles.Add(new RowStyle(SizeType.Percent,100));
        Controls.Add(layout);
        var title=LabelText("Показ екрана на Apple TV", true);
        layout.Controls.Add(title,0,0); layout.SetColumnSpan(title,3);
        var sub=LabelText("Windows → Apple TV 2 (A1378) · 720p · без звуку й запису", false);
        layout.Controls.Add(sub,0,1); layout.SetColumnSpan(sub,3);
        AddRow(layout,2,"IP приставки",address,check);
        AddRow(layout,3,"Екран",mode,null);
        AddRow(layout,4,"Плавність",profile,null);
        AddRow(layout,5,"FFmpeg",encoder,choose);
        encoder.ReadOnly=true;
        mode.DropDownStyle=profile.DropDownStyle=ComboBoxStyle.DropDownList;
        mode.Items.AddRange(new object[]{"Другий екран Windows","Дублювати основний екран"});
        profile.Items.AddRange(new object[]{"Плавний · 30 кадрів/с","Стабільний · 20 кадрів/с"});
        mode.SelectedIndex=profile.SelectedIndex=0;
        var actions=new FlowLayoutPanel {AutoSize=true,Dock=DockStyle.Fill,Margin=new Padding(0,12,0,4)};
        foreach(Button b in new[]{start,stop,copy}) { b.AutoSize=true; b.Padding=new Padding(6,1,6,1); actions.Controls.Add(b); }
        start.BackColor=Color.FromArgb(226,239,250);
        layout.Controls.Add(actions,0,6); layout.SetColumnSpan(actions,3);
        status.AutoSize=true; status.Margin=new Padding(3,4,3,8);
        status.Text="Показ вимкнено. Для перевірки IP зображення не передається.";
        layout.Controls.Add(status,0,7); layout.SetColumnSpan(status,3);
        log.Multiline=true; log.ReadOnly=true; log.Dock=DockStyle.Fill; log.ScrollBars=ScrollBars.Vertical;
        log.BackColor=Color.FromArgb(247,248,250);
        layout.Controls.Add(log,0,8); layout.SetColumnSpan(log,3);
        check.Click+=(s,e)=>Launch(true);
        start.Click+=(s,e)=>Launch(false);
        stop.Click+=(s,e)=>Stop();
        copy.Click+=(s,e)=> { if(log.TextLength>0) try { Clipboard.SetText(log.Text); } catch { MessageBox.Show("Не вдалося відкрити буфер обміну."); } };
        choose.Click+=(s,e)=> {
            using(var d=new OpenFileDialog {Filter="FFmpeg (ffmpeg*.exe)|ffmpeg*.exe",CheckFileExists=true}) {
                if(d.ShowDialog(this)==DialogResult.OK) {encoder.Text=d.FileName; Save(); }
            }
        };
        FormClosing+=(s,e)=> {
            if(running==null) {Save();return;}
            e.Cancel=true; closing=true; Stop();
        };
        LoadSettings(); Busy(false);
    }
    static Label LabelText(string t,bool big) {
        var l=new Label {AutoSize=true,Text=t,Margin=new Padding(3,5,3,8)};
        if(big) l.Font=new Font("Segoe UI",19,FontStyle.Bold);
        return l;
    }
    static void AddRow(TableLayoutPanel t,int row,string name,Control field,Button action) {
        var l=LabelText(name,false);
        t.Controls.Add(l,0,row); field.Dock=DockStyle.Fill; t.Controls.Add(field,1,row);
        if(action!=null){action.AutoSize=true;t.Controls.Add(action,2,row);}
    }
    void LoadSettings(){
        try {
            var s=File.ReadAllLines(settings);
            if(s.Length>0) address.Text=s[0];
            if(s.Length>1 && File.Exists(s[1])) encoder.Text=s[1];
            if(s.Length>2 && s[2]=="stable") profile.SelectedIndex=1;
        } catch(IOException) {} catch(UnauthorizedAccessException) {}
        var bundled=Path.Combine(baseDir,"ffmpeg.exe");
        if(encoder.TextLength==0 && File.Exists(bundled)) encoder.Text=bundled;
    }
    void Save(){
        try {
            Directory.CreateDirectory(Path.GetDirectoryName(settings));
            File.WriteAllLines(settings,new[]{address.Text.Trim(),encoder.Text,profile.SelectedIndex==1?"stable":"smooth"});
        } catch(IOException) {} catch(UnauthorizedAccessException) {}
    }
    static bool PrivateIP(string s,out IPAddress ip){
        if(!IPAddress.TryParse(s,out ip) || ip.AddressFamily!=AddressFamily.InterNetwork || ip.ToString()!=s) return false;
        byte[] b=ip.GetAddressBytes();
        return b[0]==10 || (b[0]==172 && b[1]>=16 && b[1]<=31) || (b[0]==192 && b[1]==168);
    }
    void Busy(bool busy){
        start.Enabled=check.Enabled=choose.Enabled=address.Enabled=mode.Enabled=profile.Enabled=!busy;
        stop.Enabled=busy;
    }
    void Launch(bool test){
        if(running!=null) return;
        IPAddress ip;
        if(!PrivateIP(address.Text.Trim(),out ip)){status.Text="Введи локальну IPv4-адресу з налаштувань Apple TV.";return;}
        string worker=Path.Combine(baseDir,"ScreenSwitch.Engine.exe");
        if(!File.Exists(worker)){status.Text="Не знайдено компонент програми. Розпакуй весь ZIP в одну папку.";return;}
        if(!test && !File.Exists(encoder.Text)){status.Text="Спочатку обери ffmpeg.exe.";return;}
        if(!test && MessageBox.Show(this,mode.SelectedIndex==0
            ?"Показати лише другий екран Windows? Переконайся, що на ньому немає приватних даних."
            :"Показати весь основний екран Windows, включно зі сповіщеннями?",
            "Підтвердження показу",MessageBoxButtons.OKCancel,MessageBoxIcon.Question,MessageBoxDefaultButton.Button2)!=DialogResult.OK) return;
        Save(); log.Clear(); stopping=false;
        var p=new Process {StartInfo=new ProcessStartInfo(worker) {
            Arguments="--host "+ip+" --mode "+(mode.SelectedIndex==0?"extend":"mirror")+" --preset "+
                (profile.SelectedIndex==1?"stable":"smooth")+(test?" --check":" --encoder \""+encoder.Text+"\""),
            WorkingDirectory=baseDir,UseShellExecute=false,CreateNoWindow=true,RedirectStandardInput=true,RedirectStandardOutput=true,
            StandardOutputEncoding=Encoding.UTF8
        }};
        try {p.Start();}
        catch(Exception ex) {p.Dispose();status.Text="Не вдалося запустити компонент програми.";Append(ex.GetType().Name);return;}
        running=p; Busy(true); status.Text=test?"Перевіряю приставку…":"Підключаюсь…";
        p.OutputDataReceived+=(s,e)=> {
            if(e.Data==null || IsDisposed) return;
            BeginInvoke((Action)(()=> {
                if(running!=p) return;
                Append(e.Data);
                if(!stopping && e.Data.StartsWith("Connected:")) status.Text="Триває показ. Кнопка «Зупинити» завершує сеанс.";
            }));
        };
        p.BeginOutputReadLine();
        Task.Run(() => {
            p.WaitForExit();
            int code=p.ExitCode;
            if(!IsDisposed) BeginInvoke((Action)(()=> {
                running=null; p.Dispose(); Busy(false);
                status.Text=stopping?"Показ вимкнено.":code!=0?"Не вдалося підключитися. Деталі у діагностиці нижче.":test?"Apple TV 2 знайдено. Показ не запускався.":"Показ завершено.";
                if(closing) Close();
            }));
        });
    }
    void Append(string text) {
        if(log.TextLength>12000) log.Clear();
        log.AppendText(text+Environment.NewLine);
    }
    void Stop() {
        if(running==null || stopping) return;
        stopping=true; stop.Enabled=false; status.Text="Зупиняю…";
        try { running.StandardInput.WriteLine("stop"); running.StandardInput.Flush(); running.StandardInput.Close(); }
        catch(InvalidOperationException) {} catch(IOException) {}
    }
}
