
**tools.nfs** is a simple implementation for a network file system (remote file read only) based on RPC and disk AIO, which is used a common utility to move files across machines. Developers can implement a new provider with much higher performance (e.g., using ```sendfile``` on Linux and ```TransmitFile``` on Windows).

## How to use 

Users load the module in the configuration file, and set target toggle as follows.

```
[modules]
dsn.tools.nfs

[core]
start_nfs = true

[nfs]
export_root = /path/to/export
```

Set `export_root` on every node that serves files. If omitted, the node can
still initiate copies but will not serve files. Use an existing, dedicated
directory owned by trusted operators; do not export a filesystem root or a
directory that untrusted users can modify. NFS RPC does not authenticate peers,
so restrict the RPC port to the trusted network.

Send a source directory relative to the export, or a canonical absolute path
inside it. File names must be relative to that source directory. Directory
listings omit symbolic links and junctions rather than following them.

The following service API is provided for programming in C.

```
dsn_file_copy_remote_directory
dsn_file_copy_remote_files
```

And C++. Check out the API reference for details.
```
dsn::file::copy_remote_file
dsn::file::copy_remote_directory
```

## Build new nfs providers

For the current tools, including ```nativerun```, ```emulator```, and ```fastrun```, the default provider for nfs is exactly this module, so no further configurations are required. If you want to plugin your own, you may try the following.

Register the new module into rDSN.
```
MODULE_INIT_BEGIN(nfs_node_simple) 
     dsn::tools::register_component_provider< ::dsn::service::nfs_node_simple>("my-new-nfs-provider"); 
MODULE_INIT_END 
```

Use it at runtime in configuration.

```
[core]
nfs_factory_name = my-new-nfs-provider
```
