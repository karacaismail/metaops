"""Klasör kancasının testleri.

Testler sahte bir ev klasörü kullanır. Gerçek ev klasörüne hiçbir şey yazılmaz.
Kanca betiği alt süreç olarak çalışır. Girdi JSON olarak standart girdiden gider.
"""
import json
import os
import pwd
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
KANCA = os.path.join(os.path.dirname(HERE), "kanca.py")
GERCEK_YOL = "/Users/w6x/.local/share/klasor-kancasi/kanca.py"


class KancaCase(unittest.TestCase):
    def setUp(self):
        self.ev = os.path.realpath(tempfile.mkdtemp(prefix="klasor-kancasi-ev-"))
        self.belgeler = os.path.join(self.ev, "Documents")
        self.calisma = os.path.join(self.ev, "Developer", "ajan-calisma")
        os.makedirs(self.belgeler)
        os.makedirs(os.path.join(self.calisma, "deneme"))
        with open(os.path.join(self.ev, "AGENTS.md"), "w", encoding="utf-8") as f:
            f.write("kural\n")
        with open(os.path.join(self.belgeler, "notlar.md"), "w", encoding="utf-8") as f:
            f.write("not\n")
        self.once = self.anlik()

    def tearDown(self):
        shutil.rmtree(self.ev, ignore_errors=True)

    def anlik(self):
        return sorted(os.listdir(self.ev)), sorted(os.listdir(self.belgeler))

    def calistir(self, ajan, tool_name, tool_input, cwd=None):
        olay = {
            "hook_event_name": "PreToolUse",
            "session_id": "deneme",
            "cwd": cwd or self.calisma,
            "tool_name": tool_name,
            "tool_input": tool_input,
        }
        if ajan == "codex":
            olay.update({"model": "deneme", "permission_mode": "default",
                         "tool_use_id": "1", "transcript_path": None, "turn_id": "1"})
        env = dict(os.environ, KLASOR_KANCASI_EV=self.ev)
        sonuc = subprocess.run(
            [sys.executable, "-I", "-B", KANCA, "--ajan", ajan, "--test"],
            input=json.dumps(olay), capture_output=True, text=True, env=env,
            cwd=self.calisma, timeout=30,
        )
        self.assertEqual(sonuc.returncode, 0, sonuc.stderr)
        # Kanca hiçbir zaman dosya açmaz; ev klasörü değişmemiş olmalı.
        self.assertEqual(self.anlik(), self.once)
        if not sonuc.stdout.strip():
            return None
        return json.loads(sonuc.stdout)

    def engellenir(self, ajan, tool_name, tool_input, cwd=None):
        cikti = self.calistir(ajan, tool_name, tool_input, cwd)
        self.assertIsNotNone(cikti, "kanca engellemedi: %r" % (tool_input,))
        ozel = cikti["hookSpecificOutput"]
        self.assertEqual(ozel["hookEventName"], "PreToolUse")
        self.assertEqual(ozel["permissionDecision"], "deny")
        neden = ozel["permissionDecisionReason"]
        self.assertIn(os.path.join(self.calisma, "<iş-numarası>"), neden)
        return neden

    def gecer(self, ajan, tool_name, tool_input, cwd=None):
        cikti = self.calistir(ajan, tool_name, tool_input, cwd)
        self.assertIsNone(cikti, "kanca gereksiz engelledi: %r" % (tool_input,))


class ClaudeKancasi(KancaCase):
    ajan = "claude"

    def bash(self, komut, cwd=None):
        return {"command": komut}

    # 1. ölçüt
    def test_ev_kokune_dosya_yazma_engellenir(self):
        neden = self.engellenir(self.ajan, "Write",
                                {"file_path": os.path.join(self.ev, "deneme.log"), "content": "x"})
        self.assertIn("deneme.log", neden)

    # 2. ölçüt
    def test_belgeler_kokunde_klasor_acma_engellenir(self):
        hedef = os.path.join(self.belgeler, "deneme-klasor")
        self.engellenir(self.ajan, "Bash", self.bash("mkdir " + hedef))
        self.engellenir(self.ajan, "Bash", self.bash("mkdir -p %s/alt/klasor" % hedef))

    def test_yeni_kok_klasor_icine_yazma_engellenir(self):
        self.engellenir(self.ajan, "Write",
                        {"file_path": os.path.join(self.belgeler, "yeni", "a.txt"), "content": "x"})

    def test_notebook_edit_engellenir(self):
        self.engellenir(self.ajan, "NotebookEdit",
                        {"notebook_path": os.path.join(self.ev, "yeni.ipynb"), "new_source": "x"})

    # 3. ölçüt
    def test_kabuk_komutlari_engellenir(self):
        ev = self.ev
        for komut in (
            "touch %s/deneme.log" % ev,
            "echo merhaba > %s/deneme.log" % ev,
            "echo merhaba >> %s/Documents/deneme.log" % ev,
            "echo a &> %s/cikti.log" % ev,
            "ls 2>%s/hata.log" % ev,
            "npm test | tee %s/test.log" % ev,
            "cp README.md %s/" % ev,
            "cp README.md %s/kopya.md" % ev,
            "mv eski.txt %s/Documents/yeni.txt" % ev,
            "cd %s && touch deneme.log" % ev,
            "cd %s; mkdir isler" % ev,
            "touch ~/deneme.log",
            "mkdir $HOME/deneme-klasor",
            "echo x > \"${HOME}/deneme.log\"",
            "cat > %s/not.md <<'EOF'\nmetin > baska.txt\nEOF" % ev,
        ):
            with self.subTest(komut=komut):
                self.engellenir(self.ajan, "Bash", self.bash(komut))

    def test_goreli_yol_ev_klasorunden_engellenir(self):
        self.engellenir(self.ajan, "Bash", self.bash("echo x > test.log"), cwd=self.ev)
        self.engellenir(self.ajan, "Write", {"file_path": "test.log", "content": "x"}, cwd=self.ev)

    # 5. ölçüt
    def test_alt_klasore_yazma_gecer(self):
        hedef = os.path.join(self.calisma, "deneme", "deneme.log")
        self.gecer(self.ajan, "Write", {"file_path": hedef, "content": "x"})
        self.gecer(self.ajan, "Bash", self.bash("echo x > " + hedef))
        self.gecer(self.ajan, "Bash", self.bash("mkdir -p %s/deneme/alt" % self.calisma))
        self.gecer(self.ajan, "Bash", self.bash("touch %s/Documents/notlar.md" % self.ev))
        self.gecer(self.ajan, "Bash", self.bash("echo x > test.log"))

    # 6. ölçüt
    def test_var_olan_dosyayi_duzenleme_gecer(self):
        hedef = os.path.join(self.ev, "AGENTS.md")
        self.gecer(self.ajan, "Edit", {"file_path": hedef, "old_string": "a", "new_string": "b"})
        self.gecer(self.ajan, "MultiEdit", {"file_path": hedef, "edits": []})
        self.gecer(self.ajan, "Write", {"file_path": hedef, "content": "x"})
        self.gecer(self.ajan, "Bash", self.bash("echo ek >> " + hedef))

    def test_okuma_komutlari_gecer(self):
        for komut in ("ls %s" % self.ev, "cat %s/AGENTS.md" % self.ev, "echo x > /dev/null",
                      "git -C %s status 2>/dev/null" % self.ev, "echo 'a > %s/b'" % self.ev):
            with self.subTest(komut=komut):
                self.gecer(self.ajan, "Bash", self.bash(komut))

    # AJA-5288, SecOps B-2: cd sonrası yönlendirme güncel klasöre bağlanır.
    def test_cd_sonrasi_yonlendirme_engellenir(self):
        for komut in ("cd ~ && echo x > a.log",
                      "cd ~/Documents && cat > not.md <<EOF\nmetin\nEOF",
                      "cd %s; echo x >> b.log" % self.ev):
            with self.subTest(komut=komut):
                self.engellenir(self.ajan, "Bash", self.bash(komut))
        self.gecer(self.ajan, "Bash", self.bash("cd %s && echo x > a.log" % self.calisma), cwd=self.ev)

    # AJA-5288, SecOps B-3: <<< ve tırnak içindeki << sonraki satırları gizlemez.
    def test_herestring_sonraki_satiri_gizlemez(self):
        for komut in ("cat <<< x\ntouch ~/a.log",
                      "python3 -c \"print(1 << x)\"\ntouch ~/a.log",
                      "echo '<<EOF'\ntouch ~/a.log"):
            with self.subTest(komut=komut):
                self.engellenir(self.ajan, "Bash", self.bash(komut))

    # AJA-5288, QA 2 ve SecOps B-4: disk harf büyüklüğünü ayırmaz.
    def test_farkli_harfle_yazilan_yol_engellenir(self):
        degisik = self.ev.swapcase()
        for komut in ("touch ~/documents/c.log",
                      "touch %s/a.log" % degisik,
                      "mkdir %s/DOCUMENTS/yeni" % degisik):
            with self.subTest(komut=komut):
                self.engellenir(self.ajan, "Bash", self.bash(komut))
        self.engellenir(self.ajan, "Write", {"file_path": degisik + "/a.log", "content": "x"})
        if not os.path.exists(degisik):
            return  # Linux diski harf büyüklüğünü ayırır. Var olan öğe orada başka addır.
        self.gecer(self.ajan, "Write", {"file_path": degisik + "/agents.md", "content": "x"})
        self.gecer(self.ajan, "Bash", self.bash("touch ~/developer/ajan-calisma/deneme/a.log"))

    # AJA-5288, QA 1 ve SecOps B-5: kabuk kalıplarının içindeki yazma görünür.
    def test_kabuk_kaliplari_icindeki_yazma_engellenir(self):
        for komut in (
            "if true; then touch ~/c.log; fi",
            "if [ -d x ]; then mkdir ~/yeni; else ls; fi",
            "for f in a; do touch ~/c.log; done",
            "while false; do mkdir ~/yeni; done",
            "true && { touch ~/a; }",
            "! touch ~/a",
            "time touch ~/a",
            "time -p mkdir ~/yeni",
            "env A=1 touch ~/a",
            "env -i A=1 B=2 mkdir ~/yeni",
            "A=1 env B=2 touch ~/a",
            "echo ~/a | xargs touch",
            "xargs -0 touch ~/a < liste",
            "bash -c 'touch ~/a'",
            "sh -c \"mkdir ~/yeni\"",
            "bash -lc 'cd ~ && echo x > a.log'",
            "pushd ~ && touch a",
            "pushd ~ >/dev/null; mkdir yeni; popd",
            "(cd ~ && touch a)",
        ):
            with self.subTest(komut=komut):
                self.engellenir(self.ajan, "Bash", self.bash(komut))

    def test_kabuk_kaliplari_gereksiz_engel_koymaz(self):
        for komut in (
            "if true; then touch %s/deneme/a.log; fi" % self.calisma,
            "pushd ~ && popd && touch a.log",
            "(cd ~ && ls); touch a.log",
            "bash -c 'touch a.log'",
            "echo ~/AGENTS.md | xargs touch",
        ):
            with self.subTest(komut=komut):
                self.gecer(self.ajan, "Bash", self.bash(komut))

    def test_bozuk_girdi_kancayi_durdurmaz(self):
        env = dict(os.environ, KLASOR_KANCASI_EV=self.ev)
        sonuc = subprocess.run([sys.executable, "-I", "-B", KANCA, "--ajan", self.ajan, "--test"],
                               input="{bozuk", capture_output=True, text=True, env=env, timeout=30)
        self.assertEqual(sonuc.returncode, 0)
        self.assertEqual(sonuc.stdout, "")


    # AJA-5349, açık 1: sudo seçeneğinin değeri komut sayılmaz.
    def test_sudo_secenek_degeri_komut_sayilmaz(self):
        for komut in ("sudo -u root touch ~/a",
                      "sudo -u root -H mkdir ~/yeni",
                      "sudo --user=root touch ~/a",
                      "sudo -g staff -u root echo x > ~/a.log"):
            with self.subTest(komut=komut):
                self.engellenir(self.ajan, "Bash", self.bash(komut))
        self.gecer(self.ajan, "Bash", self.bash("sudo -u root touch %s/deneme/a" % self.calisma))
        self.gecer(self.ajan, "Bash",
                   self.bash("sudo touch -t 202601010000 AGENTS.md"), cwd=self.ev)

    # AJA-5349, açık 2: git init, git clone ve unzip -d hedefi görülür.
    def test_git_ve_unzip_hedefi_engellenir(self):
        for komut in ("git init ~/depo",
                      "git init -q --bare ~/depo.git",
                      "git -C ~ init depo",
                      "git clone https://example.com/r/proje.git ~/proje",
                      "git clone --depth 1 https://example.com/r/proje.git",
                      "unzip a.zip -d ~/cikti",
                      "unzip -o a.zip -d ~/cikti",
                      "unzip -q a.zip -d%s/cikti" % self.ev):
            with self.subTest(komut=komut):
                cwd = self.ev if "depth" in komut else None
                self.engellenir(self.ajan, "Bash", self.bash(komut), cwd=cwd)

    def test_git_ve_unzip_alt_klasorde_gecer(self):
        for komut in ("git init %s/deneme/depo" % self.calisma,
                      "git init",
                      "git clone https://example.com/r/proje.git",
                      "git -C %s status" % self.ev,
                      "git commit -m 'init ~/depo'",
                      "unzip a.zip -d cikti",
                      "unzip -l a.zip"):
            with self.subTest(komut=komut):
                self.gecer(self.ajan, "Bash", self.bash(komut))

    # AJA-5349, açık 4 ve SecOps B-6: yanlış engel konmaz.
    def test_kokte_yanlis_engel_konmaz(self):
        for komut in ("ls # sayi > 5",
                      "ls  # yorum > a.log\nls",
                      "[[ a > b ]] && ls",
                      "echo \">\" yok",
                      "echo '>' yok",
                      "echo a\\>b",
                      "mkdir -m 755 Developer/is/y",
                      "touch -t 202601010000 AGENTS.md",
                      "rsync -a Developer/is host:/srv/x",
                      "ls 2>/dev/null",
                      "(( 3 > 2 )) && ls",
                      "x=$((3>2)); ls",
                      "echo $(( 1 > 2 ))"):
            with self.subTest(komut=komut):
                self.gecer(self.ajan, "Bash", self.bash(komut), cwd=self.ev)

    def test_her_klasorde_yanlis_engel_konmaz(self):
        for komut in ("cd - ; touch a",
                      "cd -; touch a",
                      "(cd ~ && ls); touch a",
                      "(cd ~; ls) ; touch a",
                      "x=$(cd ~ && ls); touch a"):
            with self.subTest(komut=komut):
                self.gecer(self.ajan, "Bash", self.bash(komut))

    # AJA-5356, SecOps B-1: [[ yalnız komut başında koşul açar.
    def test_kosul_isareti_yazmayi_gizlemez(self):
        for komut in ("echo [[ > ~/yeni",
                      "printf \"%s\" [[ >> ~/yeni",
                      "true -- [[ ; echo > ~/yeni",
                      "bash -c 'echo [[ > ~/yeni'",
                      "((echo hi) ) > ~/yeni",
                      "[[ a ; echo > ~/yeni",
                      "[[ a | echo > ~/yeni",
                      "[[ a\necho > ~/yeni"):
            with self.subTest(komut=komut):
                self.engellenir(self.ajan, "Bash", self.bash(komut))

    def test_kosul_ve_aritmetik_hala_gecer(self):
        for komut in ("[[ a > b ]]",
                      "if [[ a > b ]]; then ls; fi",
                      "true && [[ a < b ]] && ls",
                      "(( 3 > 2 ))",
                      "((x = 3 > 2)) || ls"):
            with self.subTest(komut=komut):
                self.gecer(self.ajan, "Bash", self.bash(komut), cwd=self.ev)

    # AJA-5370, SecOps B-5: komut yerine koymanın içindeki yazma denetlenir.
    def test_komut_yerine_koymadaki_yazma_engellenir(self):
        for komut in ("ls `touch ~/yeni`",
                      "echo \"$(echo > ~/yeni)\"",
                      "[[ $(echo > ~/yeni) ]]",
                      "echo $(touch ~/yeni)",
                      "echo \"a `touch ~/yeni` b\"",
                      "x=\"$(mkdir ~/yeni)\"; ls",
                      "echo \"$(echo \"$(touch ~/yeni)\")\"",
                      "cd ~ && echo \"$(touch yeni)\"",
                      "ls > \"$(touch ~/yeni)\"/x",
                      "echo `echo \\`touch ~/yeni\\``",
                      "cat <(touch ~/yeni)",
                      "echo a | tee >(cat > ~/yeni)",
                      "diff <(ls) <(mkdir ~/yeni)"):
            with self.subTest(komut=komut):
                self.engellenir(self.ajan, "Bash", self.bash(komut))

    def test_komut_yerine_koyma_gereksiz_engel_koymaz(self):
        for komut in ("[[ a > b ]]",
                      "echo \"$(date)\" > %s/x/y" % self.calisma,
                      "echo '$(touch ~/yeni)'",
                      "echo '`touch ~/yeni`'",
                      "echo \"\\$(touch ~/yeni)\"",
                      "echo \"$(( 3 > 2 ))\"",
                      "x=\"$(cd ~ && ls)\"; touch a",
                      "[[ $(date) > b ]]",
                      "diff <(ls) <(ls)",
                      "echo a | tee >(cat > %s/x/y)" % self.calisma):
            with self.subTest(komut=komut):
                self.gecer(self.ajan, "Bash", self.bash(komut))

    def test_yorum_sonrasi_satir_denetlenir(self):
        for komut in ("ls # yorum\ntouch ~/a.log",
                      "echo a#b > ~/a.log",
                      "echo \"#\" > ~/a.log"):
            with self.subTest(komut=komut):
                self.engellenir(self.ajan, "Bash", self.bash(komut))


# 4. ölçüt: aynı denemeler Codex biçimiyle yapılır.
class CodexKancasi(ClaudeKancasi):
    ajan = "codex"

    def test_bash_dizi_bicimi_engellenir(self):
        self.engellenir(self.ajan, "Bash",
                        {"command": ["bash", "-lc", "touch %s/deneme.log" % self.ev]})

    def test_apply_patch_yeni_dosya_engellenir(self):
        yama = ("*** Begin Patch\n*** Add File: %s/deneme.log\n+x\n*** End Patch\n" % self.ev)
        self.engellenir(self.ajan, "apply_patch", {"command": yama})
        self.engellenir(self.ajan, "apply_patch", {"input": yama})

    def test_apply_patch_tasima_engellenir(self):
        yama = ("*** Begin Patch\n*** Update File: %s/AGENTS.md\n*** Move to: %s/yeni.md\n"
                "@@\n-kural\n+kural\n*** End Patch\n" % (self.ev, self.ev))
        self.engellenir(self.ajan, "apply_patch", {"command": yama})

    def test_apply_patch_var_olan_dosya_ve_alt_klasor_gecer(self):
        yama = ("*** Begin Patch\n*** Update File: %s/AGENTS.md\n@@\n-kural\n+kural2\n"
                "*** Add File: %s/deneme/yeni.log\n+x\n*** End Patch\n" % (self.ev, self.calisma))
        self.gecer(self.ajan, "apply_patch", {"command": yama})

    def test_apply_patch_goreli_yol(self):
        yama = "*** Begin Patch\n*** Add File: deneme.log\n+x\n*** End Patch\n"
        self.engellenir(self.ajan, "apply_patch", {"command": yama}, cwd=self.ev)
        self.gecer(self.ajan, "apply_patch", {"command": yama})


    # AJA-5288, QA 3: Codex exec_command aracı cmd ve workdir alanlarını kullanır.
    def test_cmd_ve_workdir_alanlari_okunur(self):
        self.engellenir(self.ajan, "exec_command", {"cmd": "touch ~/a.log"})
        self.engellenir(self.ajan, "exec_command", {"cmd": "echo x > a.log", "workdir": self.ev})
        self.engellenir(self.ajan, "Bash", {"command": "mkdir yeni", "workdir": self.belgeler})
        self.engellenir(self.ajan, "exec_command", {"cmd": "touch a.log", "workdir": ".."}, cwd=self.belgeler)
        self.gecer(self.ajan, "exec_command", {"cmd": "echo x > a.log", "workdir": self.calisma}, cwd=self.ev)

    # AJA-5349, açık 3: kabuktan verilen apply_patch da denetlenir.
    def test_heredoc_apply_patch_engellenir(self):
        yama = "*** Begin Patch\n*** Add File: %s/deneme.log\n+x\n*** End Patch\n" % self.ev
        for arac, alan in (("Bash", "command"), ("shell", "command"),
                           ("exec_command", "cmd"), ("local_shell", "command")):
            for komut in ("apply_patch <<'EOF'\n%sEOF\n" % yama,
                          "cd %s && apply_patch <<\"PATCH\"\n%sPATCH" % (self.calisma, yama)):
                with self.subTest(arac=arac, komut=komut):
                    self.engellenir(self.ajan, arac, {alan: komut})

    def test_shell_dizisindeki_apply_patch_engellenir(self):
        yama = "*** Begin Patch\n*** Add File: %s/deneme.log\n+x\n*** End Patch\n" % self.ev
        self.engellenir(self.ajan, "shell", {"command": ["apply_patch", yama]})
        self.engellenir(self.ajan, "shell", {"command": ["bash", "-lc", "apply_patch <<'EOF'\n%sEOF" % yama]})
        goreli = "*** Begin Patch\n*** Add File: yeni.log\n+x\n*** End Patch\n"
        self.engellenir(self.ajan, "shell", {"command": ["apply_patch", goreli], "workdir": self.ev})

    def test_kabuktan_apply_patch_alt_klasorde_gecer(self):
        yama = ("*** Begin Patch\n*** Update File: %s/AGENTS.md\n@@\n-kural\n+kural2\n"
                "*** Add File: %s/deneme/yeni.log\n+x\n*** End Patch\n" % (self.ev, self.calisma))
        self.gecer(self.ajan, "shell", {"command": ["apply_patch", yama]})
        self.gecer(self.ajan, "exec_command", {"cmd": "apply_patch <<'EOF'\n%sEOF" % yama})
        # apply_patch çağrılmıyorsa metindeki satır yama değildir.
        self.gecer(self.ajan, "Bash", {"command": "cat > not.md <<'EOF'\n*** Add File: %s/a.log\nEOF" % self.ev})


    # AJA-5547: heredoc gövdesindeki apply_patch sözcüğü komut değildir.
    def test_heredoc_govdesindeki_apply_patch_metni_gecer(self):
        govde = ("Codex yamayı apply_patch ile verir.\n"
                 "*** Begin Patch\n*** Add File: %s/a.log\n+x\n*** End Patch\n" % self.ev)
        for arac, alan in (("Bash", "command"), ("shell", "command"),
                           ("exec_command", "cmd"), ("local_shell", "command")):
            for komut in ("cat > not.md <<'EOF'\n%sEOF\n" % govde,
                          "cd %s && cat > not.md <<\"EOF\"\n%sEOF" % (self.calisma, govde)):
                with self.subTest(arac=arac, komut=komut):
                    self.gecer(self.ajan, arac, {alan: komut})
        self.gecer(self.ajan, "shell", {"command": ["bash", "-lc", "cat > not.md <<'EOF'\n%sEOF" % govde]})

    # AJA-5547: gövdede apply_patch geçse de gerçek apply_patch yaması denetlenir.
    def test_govdesinde_apply_patch_gecen_gercek_yama_engellenir(self):
        yama = ("*** Begin Patch\n*** Add File: %s/deneme.log\n+apply_patch\n*** End Patch\n" % self.ev)
        self.engellenir(self.ajan, "Bash", {"command": "apply_patch <<'EOF'\n%sEOF\n" % yama})
        self.engellenir(self.ajan, "shell", {"command": ["bash", "-lc", "apply_patch <<'EOF'\n%sEOF" % yama]})
        self.engellenir(self.ajan, "shell", {"command": ["apply_patch", yama]})
        self.engellenir(self.ajan, "exec_command",
                        {"cmd": "cat > not.md <<'EOF'\nx\nEOF\napply_patch <<'EOF'\n%sEOF" % yama})


# AJA-5288, SecOps B-1: kanca bozulursa ya da yoksa ajan durmaz.
class KancaDayanikliligi(KancaCase):
    def kanca_kodu(self, argumanlar, girdi="{}"):
        env = dict(os.environ, KLASOR_KANCASI_EV=self.ev)
        return subprocess.run([sys.executable, "-I", "-B", KANCA, "--test"] + argumanlar,
                              input=girdi, capture_output=True, text=True, env=env, timeout=30)

    def test_yanlis_ajan_degeri_ajani_durdurmaz(self):
        for argumanlar in (["--ajan", "yanlis"], ["--ajan"], ["--bilinmeyen"], []):
            with self.subTest(argumanlar=argumanlar):
                sonuc = self.kanca_kodu(argumanlar)
                self.assertEqual(sonuc.returncode, 0, sonuc.stderr)
                self.assertEqual(sonuc.stdout, "")

    def test_yanlis_ajan_degeri_engeli_kaldirmaz(self):
        olay = json.dumps({"tool_name": "Bash", "cwd": self.calisma,
                           "tool_input": {"command": "touch ~/a.log"}})
        sonuc = self.kanca_kodu(["--ajan", "yanlis"], olay)
        self.assertEqual(sonuc.returncode, 0, sonuc.stderr)
        self.assertIn("deny", sonuc.stdout)

    def ornek_komutlari(self):
        klasor = os.path.join(os.path.dirname(HERE), "ornek")
        for ad in sorted(os.listdir(klasor)):
            with open(os.path.join(klasor, ad), encoding="utf-8") as f:
                ayar = json.load(f)
            for grup in ayar["hooks"]["PreToolUse"]:
                for kanca in grup["hooks"]:
                    yield ad, kanca["command"]

    def test_ayar_komutu_kanca_yoksa_sifirla_cikar(self):
        eksik = os.path.join(self.calisma, "yok", "kanca.py")
        komutlar = list(self.ornek_komutlari())
        self.assertEqual(len(komutlar), 2)
        for ad, komut in komutlar:
            with self.subTest(ornek=ad):
                self.assertIn(GERCEK_YOL, komut)
                sonuc = subprocess.run(["/bin/sh", "-c", komut.replace(GERCEK_YOL, eksik)],
                                       input="{}", capture_output=True, text=True, timeout=30)
                self.assertEqual(sonuc.returncode, 0, sonuc.stderr)
                self.assertEqual(sonuc.stdout, "")

    def test_ayar_komutu_kanca_varken_engeller(self):
        olay = json.dumps({"tool_name": "Bash", "cwd": self.calisma,
                           "tool_input": {"command": "touch ~/a.log"}})
        env = dict(os.environ, KLASOR_KANCASI_EV=self.ev)
        for ad, komut in self.ornek_komutlari():
            with self.subTest(ornek=ad):
                komut = komut.replace(GERCEK_YOL, KANCA).replace("/usr/bin/python3", sys.executable)
                komut += " --test"
                sonuc = subprocess.run(["/bin/sh", "-c", komut], input=olay, env=env,
                                       capture_output=True, text=True, timeout=30)
                self.assertEqual(sonuc.returncode, 0, sonuc.stderr)
                self.assertIn("deny", sonuc.stdout)
                self.assertEqual(self.anlik(), self.once)

    # AJA-5349, SecOps B-8: KLASOR_KANCASI_EV yalnız test kipinde okunur.
    def test_ev_degiskeni_test_kipi_disinda_okunmaz(self):
        gercek_ev = os.path.realpath(pwd.getpwuid(os.getuid()).pw_dir)
        yok = os.path.join(gercek_ev, "klasor-kancasi-olmayan-%d.log" % os.getpid())
        self.assertFalse(os.path.lexists(yok))
        env = dict(os.environ, KLASOR_KANCASI_EV=self.ev)

        def calistir(yol, argumanlar):
            olay = json.dumps({"tool_name": "Write", "cwd": self.calisma,
                               "tool_input": {"file_path": yol, "content": "x"}})
            return subprocess.run([sys.executable, "-I", "-B", KANCA, "--ajan", "claude"] + argumanlar,
                                  input=olay, capture_output=True, text=True, env=env, timeout=30)

        sahte = os.path.join(self.ev, "a.log")
        self.assertIn("deny", calistir(yok, []).stdout)
        self.assertEqual(calistir(sahte, []).stdout, "")
        self.assertIn("deny", calistir(sahte, ["--test"]).stdout)
        self.assertFalse(os.path.lexists(yok))


if __name__ == "__main__":
    unittest.main()
