function flush(){ if(s!=""){print b" | "s" | "g" | "(rsn?"RSN":(wpa?"WPA":"OPEN"))}; s=""; rsn=0; wpa=0 }
/^BSS /{ flush(); b=$2 }
/SSID:/{ s=substr($0,8) }
/signal:/{ g=$2 }
/RSN:/{ rsn=1 }
/WPA:/{ wpa=1 }
END{ flush() }
