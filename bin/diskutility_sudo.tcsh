#!/bin/tcsh -f
# diskutility特権処理Helper
# 許可した処理だけを実行する。任意のコマンド実行は受け付けない。

setenv PATH /sbin:/bin:/usr/sbin:/usr/bin:/usr/local/sbin:/usr/local/bin

if ( $#argv < 1 ) then
    echo "usage: diskutility_sudo.tcsh operation [arguments...]"
    exit 64
endif

switch ( "$1" )

case "smartctl-scan":
    if ( $#argv != 1 ) then
        echo "invalid arguments"
        exit 64
    endif
    exec /usr/local/sbin/smartctl --scan-open
    breaksw

case "smartctl-info":
    if ( $#argv != 3 ) then
        echo "invalid arguments"
        exit 64
    endif

    echo "$2" | /usr/bin/grep -Eq '^[A-Za-z0-9_]+$'
    if ( $status != 0 ) then
        echo "invalid device name"
        exit 64
    endif

    switch ( "$3" )
    case "auto":
        exec /usr/local/sbin/smartctl -i "/dev/$2"
        breaksw
    case "sat":
        exec /usr/local/sbin/smartctl -i -d sat "/dev/$2"
        breaksw
    case "nvme":
        echo "$2" | /usr/bin/grep -Eq '^nvme[0-9]+$'
        if ( $status != 0 ) then
            echo "invalid NVMe controller"
            exit 64
        endif
        exec /usr/local/sbin/smartctl -i -d nvme "/dev/$2"
        breaksw
    default:
        echo "invalid smartctl mode"
        exit 64
    endsw
    breaksw

case "bitlocker-read":
    if ( $#argv != 2 ) then
        echo "invalid arguments"
        exit 64
    endif

    echo "$2" | /usr/bin/grep -Eq '^[A-Za-z0-9_]+$'
    if ( $status != 0 ) then
        echo "invalid device name"
        exit 64
    endif

    exec /bin/dd "if=/dev/$2" bs=512 count=1
    breaksw

case "fstyp":
    if ( $#argv != 2 ) then
        echo "invalid arguments"
        exit 64
    endif

    echo "$2" | /usr/bin/grep -Eq '^[A-Za-z0-9_]+$'
    if ( $status != 0 ) then
        echo "invalid device name"
        exit 64
    endif

    exec /usr/sbin/fstyp -u "/dev/$2"
    breaksw

default:
    echo "unknown operation: $1"
    exit 64
endsw

exit 64
