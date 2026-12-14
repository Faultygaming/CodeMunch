using namespace System.Collections.Generic
using module ./Common.psm1
Import-Module -Name Archive.Tools
. "$PSScriptRoot/settings.ps1"

<#
.SYNOPSIS
Copies a folder into a dated archive.
#>
function Invoke-Backup {
    [CmdletBinding()]
    param(
        [Parameter(Mandatory)][string]$Source
    )
    $stamp = Get-Date -Format 'yyyyMMdd'
    Copy-Item $Source "$Source-$stamp" -Recurse
}

# Removes archives older than the limit.
function global:Remove-OldBackup($Days) {
    Get-ChildItem | Where-Object { $_.LastWriteTime -lt (Get-Date).AddDays(-$Days) }
}

filter Select-Large { if ($_.Length -gt 1MB) { $_ } }

function Test-Empty { }

class Archive {
    [string]$Path
    [int]$Count = 0

    Archive([string]$path) {
        $this.Path = $path
    }

    [int] Add([string]$file) {
        $this.Count++
        return $this.Count
    }

    static [Archive] Open([string]$path) {
        return [Archive]::new($path)
    }
}

enum Retention {
    Daily
    Weekly
}

Export-ModuleMember -Function Invoke-Backup
