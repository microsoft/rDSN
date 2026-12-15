var vm = new Vue({
    el: '#app',
    data:{
        tableData: '',
        filterKey: '',
    
        percentList: ['50%','90%','95%','99%','999%']
    },
    components: {
    },
    methods: {

    },
    watch: {
        filterKey: function (newKey, oldKey)
        {
            $('#table').DataTable().search(newKey).draw();
        }
    },
    ready: function ()
    {
        var self = this;
        var client = new cliApp("http://"+localStorage['target_server']);
        result = client.call({
                args: new command({
                cmd: "pq",
                arguments: ['table']
            }),
            async: true,
            on_success: function (data) {
                var rows;
                try {
                    rows = JSON.parse(data);
                } catch (error) {
                    alert('The profiling node returned invalid JSON.');
                    return;
                }
                if (!Array.isArray(rows) || !rows.every(function (row) {
                    return Array.isArray(row) && row.every(function (cell) {
                        return typeof cell === 'string' || typeof cell === 'number';
                    });
                })) {
                    alert('The profiling node returned invalid table data.');
                    return;
                }

                self.tableData = rows;
                $('#table').DataTable({
                    data: self.tableData,
                    columnDefs: [{
                        targets: '_all',
                        render: function (cell, type) {
                            // DataTables also parses filter values when decoding HTML entities.
                            if (typeof cell === 'string' && (type === 'display' || type === 'filter')) {
                                return $('<span>').text(cell).html();
                            }
                            return cell;
                        }
                    }]
                });
            },
            on_fail: function (xhr, textStatus, errorThrown) {}
        });
    }
});

