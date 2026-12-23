# Turns an original US Digimon World disc image into DigimonWorldPatched.bin/.cue, next to this script.
# Run it through patch.bat. The patch format is described in tools/scripts/dw1patch.py.
param([string]$Disc)

$ErrorActionPreference = 'Stop'

Add-Type -TypeDefinition @'
using System;
using System.IO;
using System.IO.Compression;
using System.Security.Cryptography;

public static class Dw1Patch
{
    const int Sector = 2352, Head = 16, Body = Sector - Head;

    static byte Bcd(int v) { return (byte)(v / 10 * 16 + v % 10); }

    static bool Same(byte[] a, byte[] b)
    {
        if (a.Length != b.Length) return false;
        for (int i = 0; i < a.Length; i++) if (a[i] != b[i]) return false;
        return true;
    }

    // Returns null when it worked, else what went wrong.
    public static string Apply(string discPath, string patchPath, string outPath)
    {
        using (FileStream file = File.OpenRead(patchPath))
        {
            BinaryReader info = new BinaryReader(file);
            if (System.Text.Encoding.ASCII.GetString(info.ReadBytes(8)) != "DW1PATCH") return "The patch file is damaged. Download the zip again.";
            int oldCount = info.ReadInt32();
            byte[] oldHash = info.ReadBytes(32);
            int newCount = info.ReadInt32();
            byte[] newHash = info.ReadBytes(32);

            string wrongDisc = "This is not the disc file the patch was made for.\n" +
                "It needs the original, unmodified US version of Digimon World as one .bin file.";
            if (new FileInfo(discPath).Length != (long)oldCount * Sector) return wrongDisc;
            byte[] old = File.ReadAllBytes(discPath);
            using (SHA256 sha = SHA256.Create())
                if (!Same(sha.ComputeHash(old), oldHash)) return wrongDisc;

            file.Position = 80;
            using (SHA256 sha = SHA256.Create())
            {
                using (FileStream output = File.Create(outPath))
                {
                    BinaryReader data = new BinaryReader(new DeflateStream(file, CompressionMode.Decompress));
                    byte[] sector = new byte[Sector];
                    for (int i = 1; i <= 10; i++) sector[i] = 0xFF;
                    sector[15] = 2;
                    int done = 0;
                    int runs = data.ReadInt32();
                    for (int run = 0; run < runs; run++)
                    {
                        int count = data.ReadInt32();
                        int source = data.ReadInt32();
                        bool differs = data.ReadByte() != 0;
                        for (int i = 0; i < count; i++)
                        {
                            int frame = done + 150;
                            sector[12] = Bcd(frame / 4500);
                            sector[13] = Bcd(frame / 75 % 60);
                            sector[14] = Bcd(frame % 75);
                            Buffer.BlockCopy(old, (source + i) * Sector + Head, sector, Head, Body);
                            if (differs)
                            {
                                byte[] xor = data.ReadBytes(Body);
                                for (int b = 0; b < Body; b++) sector[Head + b] ^= xor[b];
                            }
                            output.Write(sector, 0, Sector);
                            sha.TransformBlock(sector, 0, Sector, null, 0);
                            done++;
                        }
                    }
                    if (done != newCount) return "The patch file is damaged. Download the zip again.";
                }
                sha.TransformFinalBlock(new byte[0], 0, 0);
                if (!Same(sha.Hash, newHash)) return "The patched game came out wrong. Download the zip again.";
            }
        }
        return null;
    }
}
'@

$patch = Join-Path $PSScriptRoot 'DigimonWorld.dw1patch'
$bin = Join-Path $PSScriptRoot 'DigimonWorldPatched.bin'
$cue = Join-Path $PSScriptRoot 'DigimonWorldPatched.cue'
$part = "$bin.part"

try {
    if (-not $Disc) { throw 'Drag your Digimon World (USA) .bin file onto patch.bat.' }
    if ($Disc -like '*.cue') { $Disc = [IO.Path]::ChangeExtension($Disc, '.bin') }
    if (-not (Test-Path -LiteralPath $Disc -PathType Leaf)) { throw "Can't find the disc file: $Disc" }
    if (-not (Test-Path -LiteralPath $patch -PathType Leaf)) {
        throw 'DigimonWorld.dw1patch is missing. Unzip the whole folder first.'
    }
    $Disc = (Resolve-Path -LiteralPath $Disc).ProviderPath
    if ($Disc -eq $bin) { throw 'That is the patched game. Use your original disc file.' }

    Write-Host 'Patching, this can take a minute...'
    $problem = [Dw1Patch]::Apply($Disc, $patch, $part)
    if ($problem) { throw $problem }
    Move-Item -LiteralPath $part -Destination $bin -Force
    $lines = 'FILE "DigimonWorldPatched.bin" BINARY', '  TRACK 01 MODE2/2352', '    INDEX 01 00:00:00'
    [IO.File]::WriteAllLines($cue, [string[]]$lines)
    Write-Host 'Done. Open this file in your PS1 emulator:' -ForegroundColor Green
    Write-Host $cue
}
catch {
    if (Test-Path -LiteralPath $part) { Remove-Item -LiteralPath $part -Force }
    Write-Host $_.Exception.Message -ForegroundColor Red
    exit 1
}
