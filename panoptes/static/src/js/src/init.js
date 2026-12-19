
/*Initialization of search field. Adding a listener on the field as soon as the page loads.
* Everytime we type inside the search field,
* */

$( document ).ready(function() {
    //Sidebar (hamburger) toggle. The CoreUI template expects @coreui/coreui's
    //JS to handle these data-toggle buttons, but that bundle isn't loaded here,
    //so wire the minimal behaviour ourselves: toggle the body class the CSS
    //keys off to slide the sidebar in/out. "sidebar-lg-show" is the desktop
    //toggler, "sidebar-show" the mobile one.
    $('[data-toggle="sidebar-lg-show"]').on('click', function(event) {
        event.preventDefault();
        $('body').toggleClass('sidebar-lg-show');
    });
    $('[data-toggle="sidebar-show"]').on('click', function(event) {
        event.preventDefault();
        $('body').toggleClass('sidebar-show');
    });

    //listener for every delete table button
    $('.delete').click(function(event) {
        let button = $(event.target);
        let table = button.closest('table').DataTable();
        let row = table.row(event.target.closest('tr'));
        let id = event.target.closest('tr').firstElementChild.innerText;
        let modal = $('#deleteConfirmationModal');
        modal.attr('rowId',id);
        modal.attr('rowIndex',row.index());
        modal.attr('tableId',button.closest('table').attr('id'));
        modal.find('.modal-body').html(
            '<p>Do you want to delete workflow with ID: '+id+'?</p>');
        modal.modal('show');
    });

    //listener for deleteConfirmationModal's OK button
    $('.confirmDelete').click(function(myEvt) {
        let deleteConfirmationModal = $('#deleteConfirmationModal');
        deleteConfirmationModal.modal('hide');
         let rowId = deleteConfirmationModal.attr('rowId');
         let rowIndex = deleteConfirmationModal.attr('rowIndex');
         let tableId = deleteConfirmationModal.attr('tableId');
         deleteWorkflow(rowId,rowIndex,tableId);
    });

    //listener for every cancel table button (delegated: rows are re-drawn by DataTables)
    $(document).on('click', '.cancel', function(event) {
        let id = event.target.closest('tr').firstElementChild.innerText.trim();
        let modal = $('#cancelConfirmationModal');
        modal.attr('rowId', id);
        modal.find('.modal-body').html(
            '<p>Cancel workflow with ID: ' + id + '? This marks it as "Cancelled" so it can be deleted.</p>');
        modal.modal('show');
    });

    //listener for cancelConfirmationModal's OK button
    $('.confirmCancel').click(function() {
        let cancelConfirmationModal = $('#cancelConfirmationModal');
        cancelConfirmationModal.modal('hide');
        cancelWorkflow(cancelConfirmationModal.attr('rowId'));
    });

        //listener for deleteConfirmationModal's OK button
    $('.confirmDeleteAll').click(function() {
         deleteAllWorkflows();
    });

    //listener for deleteFailedModal's or editFailedModal's OK buttons
    $('.renameFailed, .deleteFailed').click(function(myEvt) {
        location.reload();
    });

    //initialization of all tables
    let tables = document.getElementsByClassName("fullTable");
    for(let t of tables){
        let table = $(t).DataTable({
            "ordering": true, // false to disable sorting (or any other option)
            "paging":true,
            //keep search/pagination across the live-update reloads (10 min)
            "stateSave": true,
            "stateDuration": 600,
              columnDefs: [
                  {
                      targets: "_all",
                      className: 'dt-center'
                  }],
            "initComplete": function() {
                $("#workFlowsTable_wrapper")
                    .prepend('<div class="dataTables_length"><button id="deleteAll" title="Clean up database" class="btn btn-danger delete">' +
                        '<i class="far fa-trash-alt fa-xl"></i></button></div>');
                if (this.DataTable().rows().count() === 0 ) {
                    $("#deleteAll").attr("disabled","");
                }
                else{
                    $("#deleteAll").attr("enabled","");
                }
            }
        });
        $('.dataTables_length').addClass('bs-select');
        addStatusFilter(table, t);
        addEngineFilter(table, t);

    }

    $('#deleteAll').click(function(event) {
        let modal = $('#deleteAllConfirmationModal');
        modal.find('.modal-body').html(
            '<p>This operation will delete all workflows, even running ones.<br>Do you want to delete all workflows?  </p>');
        modal.modal('show');
    });

    let informTables = document.getElementsByClassName("informTable");
    for(let t of informTables){
        $(t).DataTable({
            "ordering": false, // false to disable sorting (or any other option)
            "paging":false,
            "searching":false,
            "info":false,
              columnDefs: [
                  {
                      targets: "_all",
                      className: 'dt-center'
                  }]
        });
        $('.dataTables_length').addClass('bs-select');
    }


    //listener for add button (add button is enabled after clicking the edit button)
    $(document).on("click", ".add", function(event){
     let idColumn = event.target.closest('tr').children[0];
     let aTag = $(idColumn).children().get(0);
     let href;
     //in some tables, there's no url in the name field
     if($(aTag) && $(aTag).is("a")){
        href = aTag.href;
     }
		var empty = false;
        //getting user's input for multiple inputs, for now it's just one.
		var input = $(this).parents("tr").find('input[type="text"]');
        input.each(function(){
			if(!$(this).val()){
				$(this).addClass("error");
				empty = true;
			} else{
                $(this).removeClass("error");
            }
		});
		$(this).parents("tr").find(".error").first().focus();
		//if there's no input error
		if(!empty){
			input.each(function(){
			    let field = $(this);
			    let newValue  = $(this).val();
			    //create a tag with input as text value
                let updateData = {"name":$(this).val()};
                //call the backend to store the updatedData
                $.ajax({
                    url: "/api/workflow/" + idColumn.innerText,
                    method: "PUT",
                    contentType: "application/json",
                    data: JSON.stringify(updateData),
                    timeout: 2000,
                    async: true,
                    success: function (data, textStatus, jqXHR) {
                        if (href) {
                            let atag = "<a href='" + href + "'>" + newValue + "</a>";
                            $(field).parent("td").html(atag);
                        } else {
                            $(field).parent("td").html(newValue);
                        }
                    },
                    //in case of error, we show an error modal
                    error: function (data, jqXHR, textStatus, errorThrown) {
                        console.log("Error renaming field in database");
                        let editFailedModal = $("#editFailedModal");
                        editFailedModal.find('.modal-body').html(
                            '<p>Renaming the workflow failed, page will reload</p>');
                        editFailedModal.modal('show');
                    }
                });
			});
			$(this).parents("tr").find(".add, .edit").toggle();
		}
    });

    // Edit row's name field on edit button click
	$(document).on("click", ".edit", function(){
	    $(this).parents("tr").find("td:nth-child(2)").html('<input type="text" class="form-control" value="' + $(this).parents("tr").children().get(1).innerText + '">');
		//we hide the edit button, so that the add button can appear
	    $(this).parents("tr").find(".edit").hide();
		$(this).parents("tr").find(".add").css("display","inline-block");
    });

    startLiveUpdates();
});

/* ------------------------------------------------------------------------- *
 * Column filters: dropdowns next to the search box that filter a table's rows
 * to one value of a column, found by its header text. Backed by DataTables'
 * column search, so the selection is kept in the saved table state
 * (stateSave) and survives the live-update reloads.
 *  - "Status": on any table that has the column.
 *  - "Engine": only once the table holds workflows of more than one engine.
 * ------------------------------------------------------------------------- */

function addColumnFilter(table, tableElement, header, allLabel, minValues) {
    let columnIdx = -1;
    $(tableElement).find('thead th').each(function (i) {
        if ($(this).text().trim() === header) {
            columnIdx = i;
        }
    });
    if (columnIdx < 0) {
        return;
    }
    //collect the values that actually occur in this table
    let values = [];
    table.column(columnIdx).nodes().each(function (cell) {
        let value = $(cell).text().trim();
        if (value && values.indexOf(value) < 0) {
            values.push(value);
        }
    });
    if (values.length < minValues) {
        //no dropdown: drop a filter left over in the saved state, which would
        //otherwise hide rows with no way to undo it
        if (table.column(columnIdx).search()) {
            table.column(columnIdx).search('').draw();
        }
        return;
    }
    values.sort();
    let select = $('<select class="form-control form-control-sm d-inline-block w-auto mr-3"></select>')
        .append($('<option>').val('').text(allLabel));
    for (let value of values) {
        select.append($('<option>').val(value).text(value));
    }
    //restore a filter persisted in the saved table state
    let current = table.column(columnIdx).search();
    if (current) {
        select.val(current);
    }
    select.on('change', function () {
        table.column(columnIdx).search(this.value).draw();
    });
    $(tableElement).closest('.dataTables_wrapper').find('.dataTables_filter').prepend(select);
}

function addStatusFilter(table, tableElement) {
    addColumnFilter(table, tableElement, 'Status', 'All statuses', 1);
}

function addEngineFilter(table, tableElement) {
    addColumnFilter(table, tableElement, 'Engine', 'All engines', 2);
}

/* ------------------------------------------------------------------------- *
 * Live updates: poll the JSON API behind the current page and reload it when
 * the monitored data changes, so running workflows update without a manual
 * refresh. DataTables state (search/pagination) survives via stateSave.
 * ------------------------------------------------------------------------- */

function liveUpdateUrls() {
    let path = location.pathname;
    let m = path.match(/^\/workflow\/([^\/]+)\/job\/([^\/]+)\/?$/);
    if (m) {
        return ['/api/workflow/' + m[1] + '/job/' + m[2]];
    }
    m = path.match(/^\/workflow\/([^\/]+)\/?$/);
    if (m) {
        return ['/api/workflow/' + m[1], '/api/workflow/' + m[1] + '/jobs'];
    }
    if (path === '/' || path.startsWith('/workflows') || path.startsWith('/searchResults')) {
        return ['/api/workflows'];
    }
    return null;
}

//reduce API payloads to the fields whose change should refresh the page
function liveUpdateFingerprint(payloads) {
    let parts = [];
    for (let p of payloads) {
        if (p.workflows) {
            for (let w of p.workflows) {
                parts.push([w.id, w.name, w.status, w.jobs_done, w.jobs_total].join(':'));
            }
        } else if (p.workflow) {
            let w = p.workflow;
            parts.push([w.id, w.name, w.status, w.jobs_done, w.jobs_total].join(':'));
        } else if (p.jobs) {
            //the single-job endpoint returns an object, the list one an array
            let jobs = Array.isArray(p.jobs) ? p.jobs : [p.jobs];
            for (let j of jobs) {
                parts.push([j.jobid, j.name, j.status].join(':'));
            }
        }
    }
    return parts.sort().join('|');
}

function startLiveUpdates() {
    let urls = liveUpdateUrls();
    if (!urls) {
        return;
    }
    let lastFingerprint = null;
    let poll = function () {
        //don't interrupt the user or poll pointlessly
        if (document.hidden) return;
        if ($('input:focus').length) return;
        if ($('.modal:visible').length) return;
        Promise.all(urls.map(function (u) {
            return fetch(u).then(function (r) { return r.ok ? r.json() : null; });
        })).then(function (payloads) {
            if (payloads.some(function (p) { return p === null; })) return;
            let fp = liveUpdateFingerprint(payloads);
            if (lastFingerprint === null) {
                lastFingerprint = fp;
            } else if (fp !== lastFingerprint) {
                location.reload();
            }
        }).catch(function () {
            //server briefly unreachable; try again on the next tick
        });
    };
    poll(); //take the baseline right away, not after the first interval
    setInterval(poll, 5000);
}

window.onload = function(){
    document.getElementById("search").addEventListener("keyup", event => {
        //we don't support searching IME composition, see Microsoft IME for details
        if (event.isComposing || event.keyCode === 229) {
        //do nothing
        }
        else {
          // if the key pressed is the "enter" key, we redirect to our new page, sending the user's
          // input as a url parameter
          if (event.keyCode === 13 && document.getElementById("search").value !== "") {
              window.location.replace("/searchResults?q=" + document.getElementById("search").value)
          }
        }
});
};

function deleteWorkflow(rowId,rowIndex, tableId) {
    let table = $('#' + tableId).DataTable();
    let row = table.row(rowIndex);
    //call backend to delete the workflow
    $.ajax({
        url: "/api/workflow/" + rowId,
        method: "DELETE",
        async: true,
        timeout: 2000,
        success: function (data, textStatus, jqXHR) {
            if (location.pathname.includes("/workflow/")) {
                //if we are in a specific workflow page and we delete it, we redirect to /workflows
                location.href = "/workflows";
            } else {
                table
                    .row(row)
                    .remove()
                    .draw(false);
                //delete completed, hide the modal
                if ($('#workFlowsTable').DataTable().rows().count() === 0 ) {
                    $("#deleteAll").attr("disabled","");
                }
                $('#deleteConfirmationModal').modal('hide');
            }
        },
        //on error, show fail modal
        error: function (jqXHR, textStatus, errorThrown) {
            let deleteFailedModal = $("#deleteFailedModal");
            //a running workflow is protected: guide the user to cancel it first
            if (jqXHR && jqXHR.status === 403) {
                deleteFailedModal.find('.modal-body').html(
                    '<p>This workflow is still running, so it cannot be deleted.<br>' +
                    'Cancel it first (the yellow <i class="fas fa-ban"></i> button), then delete it.</p>');
            } else {
                deleteFailedModal.find('.modal-body').html(
                    '<p>Deleting the workflow failed, page will reload</p>');
            }
            deleteFailedModal.modal('show');
        }
    });
}

function cancelWorkflow(rowId) {
    //call backend to mark the workflow as Cancelled, then reload so the new
    //state is reflected and the workflow becomes deletable
    $.ajax({
        url: "/api/workflow/" + rowId + "/cancel",
        method: "POST",
        async: true,
        timeout: 2000,
        success: function (data, textStatus, jqXHR) {
            location.reload();
        },
        //on error, show fail modal
        error: function (data, jqXHR, textStatus, errorThrown) {
            let deleteFailedModal = $("#deleteFailedModal");
            deleteFailedModal.find('.modal-body').html(
                '<p>Cancelling the workflow failed, page will reload</p>');
            deleteFailedModal.modal('show');
        }
    });
}

function deleteAllWorkflows(){
     let table = $('#workFlowsTable').DataTable();
     //call backend to delete the workflow
     $.ajax({
         url: "/api/workflows/all",
         method: "DELETE",
         async: true,
         timeout: 2000,
         success: function (data, textStatus, jqXHR) {
             table
                 .clear()
                 .draw(false);
                 //delete completed, hide the modal
                if ($('#workFlowsTable').DataTable().rows().count() === 0 ) {
                    $("#deleteAll").attr("disabled","");
                }
             $('#deleteAllConfirmationModal').modal('hide');
         },
         //on error, show fail modal
         error: function (data, jqXHR, textStatus, errorThrown) {
             let deleteFailedModal = $("#deleteFailedModal");
             deleteFailedModal.find('.modal-body').html(
                 '<p>Deleting all workflows failed, page will reload</p>');
             deleteFailedModal.modal('show');
         }
     });
}
