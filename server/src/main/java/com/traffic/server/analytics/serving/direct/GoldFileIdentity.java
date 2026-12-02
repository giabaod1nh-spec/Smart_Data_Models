package com.traffic.server.analytics.serving.direct;

import com.sun.jna.*;
import com.sun.jna.win32.StdCallLibrary;
import java.math.BigInteger;
import java.nio.charset.StandardCharsets;
import java.nio.file.*;
import java.io.IOException;
import java.util.*;

/** Same read-only volume/inode identity used by Python stat on Windows and POSIX.
 * Java 21 BasicFileAttributes.fileKey() is null on the supported Windows host.
 */
public final class GoldFileIdentity {
    private GoldFileIdentity(){}
    public interface Kernel extends StdCallLibrary {
        Kernel INSTANCE=Native.load("kernel32",Kernel.class);
        Pointer CreateFileW(WString name,int access,int share,Pointer security,int creation,int flags,Pointer template);
        boolean GetFileInformationByHandleEx(Pointer file,int kind,Pointer output,int size);
        boolean CloseHandle(Pointer file);
    }
    public static byte[] markerFor(Path file) throws IOException {
        if(Platform.isWindows())return windows(file,false);
        var dev=Files.getAttribute(file,"unix:dev",LinkOption.NOFOLLOW_LINKS);
        var ino=Files.getAttribute(file,"unix:ino",LinkOption.NOFOLLOW_LINKS);
        long links=((Number)Files.getAttribute(file,"unix:nlink",LinkOption.NOFOLLOW_LINKS)).longValue();
        if(links!=1||Files.isSymbolicLink(file))throw GoldCanonical.integrity();
        return (Long.toUnsignedString(((Number)dev).longValue())+":"+Long.toUnsignedString(((Number)ino).longValue())+"\n")
            .getBytes(StandardCharsets.US_ASCII);
    }
    public static void safeDirectory(Path directory) throws IOException {
        if(Platform.isWindows()){windows(directory,true);return;}
        var attributes=Files.readAttributes(directory,java.nio.file.attribute.BasicFileAttributes.class,LinkOption.NOFOLLOW_LINKS);
        if(!attributes.isDirectory()||attributes.isSymbolicLink())throw GoldCanonical.integrity();
    }
    private static byte[] windows(Path file,boolean directory) throws IOException {
        Pointer handle=Kernel.INSTANCE.CreateFileW(new WString(file.toAbsolutePath().toString()),
            0x80,7,null,3,0x02000000|0x00200000,null);
        if(handle==null||Pointer.nativeValue(handle)==-1)throw new IOException("Gold file identity unavailable");
        try(var identity=new Memory(24);var tag=new Memory(8);var standard=new Memory(24)){
            if(!Kernel.INSTANCE.GetFileInformationByHandleEx(handle,18,identity,24)
                ||!Kernel.INSTANCE.GetFileInformationByHandleEx(handle,9,tag,8)
                ||!Kernel.INSTANCE.GetFileInformationByHandleEx(handle,1,standard,24))
                throw new IOException("Gold file identity unavailable");
            if((tag.getInt(0)&0x400)!=0||(!directory&&standard.getInt(16)!=1)
                ||(standard.getByte(21)!=0)!=directory)throw GoldCanonical.integrity();
            byte[] inode=identity.getByteArray(8,16);
            for(int i=0;i<8;i++){byte b=inode[i];inode[i]=inode[15-i];inode[15-i]=b;}
            String volume=Long.toUnsignedString(identity.getLong(0));
            return (volume+":"+new BigInteger(1,inode)+"\n").getBytes(StandardCharsets.US_ASCII);
        }finally{Kernel.INSTANCE.CloseHandle(handle);}
    }
}
